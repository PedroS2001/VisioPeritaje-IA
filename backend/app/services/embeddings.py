"""Embeddings visuales de 768 dimensiones y detección antifraude sobre pgvector HNSW."""

from __future__ import annotations

import asyncio
import io
import logging
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any
from uuid import UUID

import cv2
import numpy as np
from fastapi import Request
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.claim import FotoSiniestro, Siniestro
from app.services.storage import StorageAdapter

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSION = 768

_TARGET_SIZE = 256
_QUANT_4 = Decimal("0.0001")
_ZERO_DEC = Decimal("0.0000")
_ONE_DEC = Decimal("1.0000")
_EPS = 1e-6

# Pesos relativos por bloque (DCT estructura, HOG gradientes, color LAB/HSV, energía textura)
_DEFAULT_BLOCK_WEIGHTS: tuple[float, float, float, float] = (1.30, 1.30, 0.95, 1.00)


class EmbeddingError(Exception):
    """Error base de la capa de embeddings visuales y screening antifraude."""


class EmbeddingConfigurationError(EmbeddingError):
    """Error de configuración o dependencias faltantes del proveedor de embeddings."""


class EmbeddingComputationError(EmbeddingError):
    """Error al decodificar la imagen o validar/calcular el vector de 768 dimensiones."""


class ScreeningTimeoutError(EmbeddingError):
    """Error cuando la consulta HNSW en pgvector supera el statement_timeout de 500 ms."""


@dataclass(frozen=True, slots=True)
class FraudScreeningMatch:
    """Coincidencia candidata recuperada mediante similitud coseno en pgvector HNSW."""

    foto_id: UUID
    claim_id: UUID
    cosine_similarity: Decimal


@dataclass(frozen=True, slots=True)
class FraudScreeningResult:
    """Resultado agregado del screening antifraude para las fotografías de un siniestro."""

    max_cosine_similarity: Decimal
    duplicate_detected: bool
    twin_claim_id: UUID | None
    matched_photo_id: UUID | None
    evaluated_photos: int
    matches: tuple[FraudScreeningMatch, ...]


class EmbeddingProviderInterface(ABC):
    """Interfaz común Local-Ready para proveedores de embeddings visuales de 768 dimensiones."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identificador del proveedor activo ('perceptual_768' o 'siglip_local')."""

    @abstractmethod
    def compute_embedding(self, image_bytes: bytes) -> list[float]:
        """Calcula un vector normalizado L2 de exactamente 768 dimensiones."""

    async def compute_embedding_async(self, image_bytes: bytes) -> list[float]:
        """Ejecuta el cálculo CPU/GPU del embedding sin bloquear el event loop."""
        return await asyncio.to_thread(self.compute_embedding, image_bytes)


@lru_cache(maxsize=1)
def _dct_zigzag_indices() -> tuple[np.ndarray, np.ndarray]:
    """Devuelve índices (u, v) de las primeras 96 frecuencias AC bajas en orden radial."""
    pairs = [
        (u, v)
        for u in range(16)
        for v in range(16)
        if not (u == 0 and v == 0)
    ]
    pairs.sort(key=lambda pair: (pair[0] + pair[1], max(pair[0], pair[1]), pair[0]))
    selected = pairs[:96]
    rows = np.array([p[0] for p in selected], dtype=np.intp)
    cols = np.array([p[1] for p in selected], dtype=np.intp)
    return rows, cols


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    """Normaliza un vector en norma L2 devolviendo ceros si la norma es despreciable."""
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if not math.isfinite(norm) or norm < 1e-12:
        return np.zeros_like(arr, dtype=np.float32)
    return arr / norm


def _deterministic_flat_embedding() -> list[float]:
    """Vector unitario determinístico para imágenes completamente planas."""
    vec = [0.0] * EMBEDDING_DIMENSION
    vec[0] = 1.0
    return vec


def _validate_embedding_vector(vector: Sequence[float]) -> list[float]:
    """Valida longitud 768 y finitud de todos los componentes del embedding."""
    values = [float(x) for x in vector]
    if len(values) != EMBEDDING_DIMENSION:
        raise EmbeddingComputationError(
            f"El embedding debe tener exactamente {EMBEDDING_DIMENSION} dimensiones "
            f"(recibidas: {len(values)})."
        )
    if any(not math.isfinite(val) for val in values):
        raise EmbeddingComputationError("El embedding contiene valores no finitos (NaN o Inf).")
    return values


def _standardize_luminance(l_plane: np.ndarray) -> np.ndarray:
    """Estandariza luminancia a media 0 y desviación estándar 1 evitando división por cero."""
    l_f32 = l_plane.astype(np.float32)
    mean = float(np.mean(l_f32))
    std = float(np.std(l_f32))
    if std < 1e-5:
        return np.zeros_like(l_f32, dtype=np.float32)
    return (l_f32 - mean) / std


def _center_crop(array: np.ndarray, ratio: float) -> np.ndarray:
    """Extrae un recorte central proporcional preservando al menos 1 píxel por lado."""
    h, w = array.shape[:2]
    crop_h = max(1, int(round(h * ratio)))
    crop_w = max(1, int(round(w * ratio)))
    y0 = max(0, (h - crop_h) // 2)
    x0 = max(0, (w - crop_w) // 2)
    return array[y0 : y0 + crop_h, x0 : x0 + crop_w]


def _soft_orientation_hist(
    angle: np.ndarray,
    mag: np.ndarray,
    num_bins: int,
) -> np.ndarray:
    """Calcula histograma de orientaciones con interpolación bilineal circular y raíz Hellinger."""
    flat_angle = angle.reshape(-1)
    flat_mag = mag.reshape(-1)
    bin_pos = (flat_angle / np.pi) * num_bins
    idx0 = np.floor(bin_pos).astype(np.int32) % num_bins
    frac = (bin_pos - np.floor(bin_pos)).astype(np.float32)
    idx1 = (idx0 + 1) % num_bins

    hist = np.zeros(num_bins, dtype=np.float32)
    np.add.at(hist, idx0, flat_mag * (1.0 - frac))
    np.add.at(hist, idx1, flat_mag * frac)
    total = float(np.sum(hist))
    if total <= 1e-9:
        return hist
    return np.sqrt(hist / total)


def _grid_cells(h: int, w: int, rows: int, cols: int) -> list[tuple[int, int, int, int]]:
    """Genera límites enteros (y0, y1, x0, x1) para una grilla espacial rows x cols."""
    ys = np.linspace(0, h, rows + 1, dtype=int)
    xs = np.linspace(0, w, cols + 1, dtype=int)
    return [
        (int(ys[r]), int(ys[r + 1]), int(xs[c]), int(xs[c + 1]))
        for r in range(rows)
        for c in range(cols)
    ]


def _soft_1d_hist(
    values: np.ndarray,
    *,
    num_bins: int,
    low: float,
    high: float,
    weights: np.ndarray | None = None,
    circular: bool = False,
) -> np.ndarray:
    """Calcula histograma 1D suavizado (Hellinger) robusto ante desplazamientos leves de brillo."""
    span = max(high - low, 1e-6)
    flat_vals = values.astype(np.float32).reshape(-1)
    flat_w = (
        np.ones_like(flat_vals, dtype=np.float32)
        if weights is None
        else weights.astype(np.float32).reshape(-1)
    )
    scaled = ((flat_vals - low) / span) * num_bins
    if circular:
        idx0 = np.floor(scaled).astype(np.int32) % num_bins
        frac = (scaled - np.floor(scaled)).astype(np.float32)
        idx1 = (idx0 + 1) % num_bins
    else:
        clamped = np.clip(scaled - 0.5, 0.0, float(num_bins - 1))
        idx0 = np.floor(clamped).astype(np.int32)
        frac = (clamped - idx0).astype(np.float32)
        idx1 = np.minimum(idx0 + 1, num_bins - 1)

    hist = np.zeros(num_bins, dtype=np.float32)
    np.add.at(hist, idx0, flat_w * (1.0 - frac))
    np.add.at(hist, idx1, flat_w * frac)
    total = float(np.sum(hist))
    if total <= 1e-9:
        return hist
    return np.sqrt(hist / total)


class Perceptual768EmbeddingProvider(EmbeddingProviderInterface):
    """Proveedor CPU determinístico de 768 dimensiones cloud-safe (< 512 MB RAM)."""

    def __init__(
        self,
        *,
        block_weights: tuple[float, float, float, float] = _DEFAULT_BLOCK_WEIGHTS,
    ) -> None:
        if len(block_weights) != 4 or any(w < 0 or not math.isfinite(w) for w in block_weights):
            raise EmbeddingConfigurationError(
                "block_weights debe tener exactamente 4 pesos finitos no negativos."
            )
        self._block_weights = block_weights

    @property
    def provider_name(self) -> str:
        return "perceptual_768"

    def _extract_dct_block(self, l_norm: np.ndarray) -> np.ndarray:
        """Bloque 1 (192d): DCT 2D AC bajas frecuencias sobre 256x256 y recorte central 85%."""
        rows, cols = _dct_zigzag_indices()

        dct_full = cv2.dct(l_norm)
        full_ac = dct_full[rows, cols]
        full_ac = np.sign(full_ac) * np.sqrt(np.abs(full_ac))

        cropped = _center_crop(l_norm, 0.85)
        cropped_resized = cv2.resize(
            cropped, (_TARGET_SIZE, _TARGET_SIZE), interpolation=cv2.INTER_AREA
        )
        cropped_norm = _standardize_luminance(cropped_resized)
        dct_crop = cv2.dct(cropped_norm)
        crop_ac = dct_crop[rows, cols]
        crop_ac = np.sign(crop_ac) * np.sqrt(np.abs(crop_ac))

        return _l2_normalize(np.concatenate([_l2_normalize(full_ac), _l2_normalize(crop_ac)]))

    def _extract_gradient_pyramid_block(self, l_norm: np.ndarray) -> np.ndarray:
        """Bloque 2 (256d): pirámide espacial de orientaciones Sobel sobre luminancia."""
        gx = cv2.Sobel(l_norm, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(l_norm, cv2.CV_32F, 0, 1, ksize=3)
        mag = np.hypot(gx, gy)
        angle = np.mod(np.arctan2(gy, gx), np.pi)

        parts: list[np.ndarray] = []
        h, w = l_norm.shape

        # 1x1 (8) + 2x2 (32) + 4x4 (128) = 168 dims
        for grid_size in (1, 2, 4):
            for y0, y1, x0, x1 in _grid_cells(h, w, grid_size, grid_size):
                parts.append(_soft_orientation_hist(angle[y0:y1, x0:x1], mag[y0:y1, x0:x1], 8))

        # Centro 80% en grilla 3x3 = 9 * 8 = 72 dims
        c_angle = _center_crop(angle, 0.80)
        c_mag = _center_crop(mag, 0.80)
        ch, cw = c_angle.shape
        for y0, y1, x0, x1 in _grid_cells(ch, cw, 3, 3):
            parts.append(_soft_orientation_hist(c_angle[y0:y1, x0:x1], c_mag[y0:y1, x0:x1], 8))

        # Histograma global de 16 bins = 16 dims -> total 256 dims
        parts.append(_soft_orientation_hist(angle, mag, 16))
        return _l2_normalize(np.concatenate(parts))

    def _extract_color_pyramid_block(self, lab: np.ndarray, hsv: np.ndarray) -> np.ndarray:
        """Bloque 3 (192d): pirámide cromática LAB (a,b) + HSV (H,S) global + 2x2 + centro 70%."""
        a_ch = lab[:, :, 1]
        b_ch = lab[:, :, 2]
        h_ch = hsv[:, :, 0]
        s_ch = hsv[:, :, 1]

        h, w = a_ch.shape
        regions: list[tuple[int, int, int, int]] = [(0, h, 0, w)]
        regions.extend(_grid_cells(h, w, 2, 2))

        margin_y = (h - max(1, int(round(h * 0.70)))) // 2
        margin_x = (w - max(1, int(round(w * 0.70)))) // 2
        regions.append((margin_y, h - margin_y, margin_x, w - margin_x))

        parts: list[np.ndarray] = []
        for y0, y1, x0, x1 in regions:
            s_patch = s_ch[y0:y1, x0:x1].astype(np.float32)
            hue_weights = (s_patch / 255.0) + 0.05
            parts.append(_soft_1d_hist(a_ch[y0:y1, x0:x1], num_bins=8, low=0.0, high=256.0))
            parts.append(_soft_1d_hist(b_ch[y0:y1, x0:x1], num_bins=8, low=0.0, high=256.0))
            parts.append(
                _soft_1d_hist(
                    h_ch[y0:y1, x0:x1],
                    num_bins=8,
                    low=0.0,
                    high=180.0,
                    weights=hue_weights,
                    circular=True,
                )
            )
            parts.append(_soft_1d_hist(s_patch, num_bins=8, low=0.0, high=256.0))

        return _l2_normalize(np.concatenate(parts))

    def _extract_texture_energy_block(self, l_norm: np.ndarray) -> np.ndarray:
        """Bloque 4 (128d): energía de bordes y textura multiescala centrada por banda."""
        blurred = cv2.GaussianBlur(l_norm, (0, 0), sigmaX=2.0)

        def _sobel_mag(img: np.ndarray) -> np.ndarray:
            gx = cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3)
            return np.hypot(gx, gy)

        bands = (
            _sobel_mag(l_norm),
            np.abs(cv2.Laplacian(l_norm, cv2.CV_32F, ksize=3)),
            _sobel_mag(blurred),
            np.abs(cv2.Laplacian(blurred, cv2.CV_32F, ksize=3)),
        )

        parts: list[np.ndarray] = []
        for band in bands:
            log_energy = np.log1p(band)
            global_mean = float(np.mean(log_energy))
            global_std = float(np.std(log_energy))
            denom = max(global_std, 1e-4)
            centered = (log_energy - global_mean) / denom

            h, w = centered.shape
            cell_vals: list[float] = [float(np.mean(centered))]
            for grid_size in (2, 4):
                for y0, y1, x0, x1 in _grid_cells(h, w, grid_size, grid_size):
                    cell_vals.append(float(np.mean(centered[y0:y1, x0:x1])))

            c_band = _center_crop(centered, 0.80)
            ch, cw = c_band.shape
            for y0, y1, x0, x1 in _grid_cells(ch, cw, 3, 3):
                cell_vals.append(float(np.mean(c_band[y0:y1, x0:x1])))

            # P90 relativo al nivel medio y razón de pico vs dispersión
            p90_rel = float(np.percentile(centered, 90))
            skew_proxy = float(np.mean(np.tanh(centered)))
            cell_vals.extend([p90_rel, skew_proxy])

            parts.append(_l2_normalize(np.array(cell_vals, dtype=np.float32)))

        return _l2_normalize(np.concatenate(parts))

    def compute_embedding(self, image_bytes: bytes) -> list[float]:
        """Calcula el descriptor visual determinístico de 768 dimensiones sobre CPU."""
        if not isinstance(image_bytes, (bytes, bytearray, memoryview)) or len(image_bytes) == 0:
            raise EmbeddingComputationError("Los bytes de imagen están vacíos.")

        raw = np.frombuffer(bytes(image_bytes), dtype=np.uint8)
        bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if bgr is None or bgr.size == 0:
            raise EmbeddingComputationError("No se pudo decodificar la imagen para embedding.")

        resized_bgr = cv2.resize(bgr, (_TARGET_SIZE, _TARGET_SIZE), interpolation=cv2.INTER_AREA)
        if float(np.std(resized_bgr.astype(np.float32))) < 1e-5:
            return _deterministic_flat_embedding()

        lab = cv2.cvtColor(resized_bgr, cv2.COLOR_BGR2LAB)
        hsv = cv2.cvtColor(resized_bgr, cv2.COLOR_BGR2HSV)
        l_norm = _standardize_luminance(lab[:, :, 0])

        w1, w2, w3, w4 = self._block_weights
        b1 = self._extract_dct_block(l_norm) * np.float32(w1)
        b2 = self._extract_gradient_pyramid_block(l_norm) * np.float32(w2)
        b3 = self._extract_color_pyramid_block(lab, hsv) * np.float32(w3)
        b4 = self._extract_texture_energy_block(l_norm) * np.float32(w4)

        combined = np.concatenate([b1, b2, b3, b4]).astype(np.float32)
        normalized = _l2_normalize(combined)
        if float(np.linalg.norm(normalized)) < 1e-12:
            return _deterministic_flat_embedding()

        return _validate_embedding_vector(normalized.tolist())


class SigLipLocalEmbeddingProvider(EmbeddingProviderInterface):
    """Proveedor opcional SigLIP-768 vía PyTorch/Transformers con importación lazy."""

    def __init__(
        self,
        *,
        model_name: str = "google/siglip-base-patch16-384",
        model: Any | None = None,
        processor: Any | None = None,
        device: str | None = None,
    ) -> None:
        self._model_name = model_name
        self._model = model
        self._processor = processor
        self._device = device

    @property
    def provider_name(self) -> str:
        return "siglip_local"

    def _ensure_loaded(self) -> tuple[Any, Any, Any]:
        try:
            import torch  # type: ignore[import-not-found]
        except ImportError as exc:
            raise EmbeddingConfigurationError(
                "El proveedor 'siglip_local' requiere las librerías opcionales 'torch' y "
                "'transformers'. Instale los extras locales o configure "
                "EMBEDDING_PROVIDER=perceptual_768."
            ) from exc

        if self._model is not None and self._processor is not None:
            device = self._device or "cpu"
            return torch, self._model, self._processor, device  # type: ignore[return-value]

        try:
            from transformers import AutoModel, AutoProcessor  # type: ignore[import-not-found]
        except ImportError as exc:
            raise EmbeddingConfigurationError(
                "El proveedor 'siglip_local' requiere la librería opcional 'transformers'. "
                "Instale los extras locales o configure EMBEDDING_PROVIDER=perceptual_768."
            ) from exc

        device = self._device or ("cuda" if torch.cuda.is_available() else "cpu")
        self._processor = AutoProcessor.from_pretrained(self._model_name)
        self._model = AutoModel.from_pretrained(self._model_name).to(device)
        self._model.eval()
        return torch, self._model, self._processor, device  # type: ignore[return-value]

    def _load_runtime(self) -> tuple[Any, Any, Any, str]:
        if self._model is not None and self._processor is not None:
            try:
                import torch  # type: ignore[import-not-found]
            except ImportError:
                torch = None
            return torch, self._model, self._processor, self._device or "cpu"
        return self._ensure_loaded()  # type: ignore[return-value]

    def compute_embedding(self, image_bytes: bytes) -> list[float]:
        """Calcula el embedding SigLIP de 768 dimensiones sobre una imagen RGB."""
        if not isinstance(image_bytes, (bytes, bytearray, memoryview)) or len(image_bytes) == 0:
            raise EmbeddingComputationError("Los bytes de imagen están vacíos.")

        torch, model, processor, device = self._load_runtime()

        try:
            with Image.open(io.BytesIO(bytes(image_bytes))) as img:
                rgb_image = img.convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise EmbeddingComputationError(
                "No se pudo decodificar la imagen para SigLIP."
            ) from exc

        inputs = processor(images=rgb_image, return_tensors="pt")
        if hasattr(inputs, "to") and torch is not None:
            inputs = inputs.to(device)

        if torch is not None:
            with torch.no_grad():
                features = model.get_image_features(**inputs)
        else:
            features = model.get_image_features(**inputs)

        if hasattr(features, "detach"):
            vec_np = features.detach().cpu().numpy().reshape(-1)
        else:
            vec_np = np.asarray(features, dtype=np.float32).reshape(-1)

        normalized = _l2_normalize(vec_np)
        if float(np.linalg.norm(normalized)) < 1e-12:
            if len(vec_np) != EMBEDDING_DIMENSION:
                raise EmbeddingComputationError(
                    f"SigLIP devolvió {len(vec_np)} dimensiones; "
                    f"se esperaban {EMBEDDING_DIMENSION}."
                )
            return _deterministic_flat_embedding()

        return _validate_embedding_vector(normalized.tolist())


def create_embedding_provider(settings: Settings | None = None) -> EmbeddingProviderInterface:
    """Instancia el proveedor de embeddings configurado por EMBEDDING_PROVIDER."""
    cfg = settings or get_settings()
    provider_key = cfg.embedding_provider.strip().lower()
    if provider_key == "perceptual_768":
        return Perceptual768EmbeddingProvider()
    if provider_key == "siglip_local":
        return SigLipLocalEmbeddingProvider()
    raise EmbeddingConfigurationError(
        f"EMBEDDING_PROVIDER no soportado: '{cfg.embedding_provider}'. "
        "Use 'perceptual_768' o 'siglip_local'."
    )


def get_embedding_provider(request: Request) -> EmbeddingProviderInterface:
    """Dependencia FastAPI que resuelve el EmbeddingProviderInterface desde app.state."""
    provider: EmbeddingProviderInterface | None = getattr(
        request.app.state, "embedding_provider", None
    )
    if provider is None:
        settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
        provider = create_embedding_provider(settings)
        request.app.state.embedding_provider = provider
    return provider


def _quantize_similarity(raw_similarity: Any) -> Decimal:
    """Cuantiza similitud coseno a 4 decimales clamped en [0.0000, 1.0000]."""
    val = Decimal(str(raw_similarity)).quantize(_QUANT_4, rounding=ROUND_HALF_UP)
    if val < _ZERO_DEC:
        return _ZERO_DEC
    if val > _ONE_DEC:
        return _ONE_DEC
    return val


def _to_decimal_threshold(threshold: float | Decimal) -> Decimal:
    """Convierte el umbral antifraude a Decimal cuantizado."""
    return threshold if isinstance(threshold, Decimal) else Decimal(str(threshold))


def _is_statement_timeout_error(exc: DBAPIError) -> bool:
    """Detecta si una DBAPIError de PostgreSQL/asyncpg corresponde a statement_timeout."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None)
    if sqlstate == "57014":
        return True
    orig_name = type(orig).__name__ if orig is not None else ""
    if "QueryCanceled" in orig_name:
        return True
    msg = str(exc).lower()
    return "statement timeout" in msg or "querycanceled" in msg or "canceling statement" in msg


async def search_similar_claim_photos(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    claim_id: UUID,
    target_embedding: Sequence[float],
    threshold: float | Decimal = Decimal("0.88"),
    limit: int = 5,
) -> list[FraudScreeningMatch]:
    """Busca fotos gemelas en pgvector HNSW dentro del tenant excluyendo el mismo siniestro."""
    validated_embedding = _validate_embedding_vector(target_embedding)
    if limit <= 0:
        return []

    threshold_dec = _to_decimal_threshold(threshold)
    fetch_limit = max(limit, limit + 5)
    distance_expr = FotoSiniestro.embedding_siglip_768.cosine_distance(validated_embedding)
    stmt = (
        select(
            FotoSiniestro.id,
            FotoSiniestro.siniestro_id,
            (1.0 - distance_expr).label("cosine_similarity"),
        )
        .where(
            FotoSiniestro.tenant_id == tenant_id,
            FotoSiniestro.siniestro_id != claim_id,
            FotoSiniestro.embedding_siglip_768.is_not(None),
        )
        .order_by(distance_expr.asc())
        .limit(fetch_limit)
    )

    prev_timeout_raw = (await db.execute(text("SHOW statement_timeout"))).scalar_one()
    prev_timeout = str(prev_timeout_raw).strip() or "0"
    try:
        async with db.begin_nested():
            await db.execute(text("SET LOCAL statement_timeout = '500ms'"))
            rows = (await db.execute(stmt)).all()
    except DBAPIError as exc:
        try:
            await db.execute(
                text("SELECT set_config('statement_timeout', :prev_timeout, true)"),
                {"prev_timeout": prev_timeout},
            )
        except Exception:
            logger.debug("No se pudo restaurar statement_timeout tras error pgvector.")
        if _is_statement_timeout_error(exc):
            raise ScreeningTimeoutError(
                "La consulta de similitud pgvector excedió el límite de 500 ms."
            ) from exc
        raise
    finally:
        try:
            if db.in_transaction():
                await db.execute(
                    text("SELECT set_config('statement_timeout', :prev_timeout, true)"),
                    {"prev_timeout": prev_timeout},
                )
        except Exception:
            logger.debug("No se pudo restaurar statement_timeout tras consulta pgvector.")

    candidates: list[FraudScreeningMatch] = []
    for foto_id, siniestro_id, raw_similarity in rows:
        if raw_similarity is None:
            continue
        similarity = _quantize_similarity(raw_similarity)
        if similarity >= threshold_dec:
            candidates.append(
                FraudScreeningMatch(
                    foto_id=foto_id,
                    claim_id=siniestro_id,
                    cosine_similarity=similarity,
                )
            )

    if not candidates:
        return []

    candidate_claim_ids = tuple({match.claim_id for match in candidates})
    derived_twin_ids = set(
        (
            await db.execute(
                select(Siniestro.id).where(
                    Siniestro.tenant_id == tenant_id,
                    Siniestro.id.in_(candidate_claim_ids),
                    Siniestro.twin_claim_id == claim_id,
                )
            )
        )
        .scalars()
        .all()
    )

    matches = [match for match in candidates if match.claim_id not in derived_twin_ids]
    return matches[:limit]


async def compute_and_screen_claim_photos(
    db: AsyncSession,
    storage: StorageAdapter,
    embedding_provider: EmbeddingProviderInterface,
    siniestro: Siniestro,
    *,
    threshold: float | Decimal = Decimal("0.88"),
) -> FraudScreeningResult:
    """Genera embeddings faltantes desde WebP y ejecuta screening antifraude EXC-03."""
    threshold_dec = _to_decimal_threshold(threshold)
    valid_photos = [foto for foto in siniestro.fotos if bool(foto.validacion_forense_ok)]

    updated = False
    for foto in valid_photos:
        if foto.embedding_siglip_768 is None:
            retrieved = await storage.get_webp(foto.s3_key_webp_1024)
            foto.embedding_siglip_768 = await embedding_provider.compute_embedding_async(
                retrieved.data
            )
            updated = True

    if updated:
        await db.flush()

    all_matches: list[FraudScreeningMatch] = []
    for foto in valid_photos:
        if foto.embedding_siglip_768 is None:
            continue
        photo_matches = await search_similar_claim_photos(
            db,
            tenant_id=siniestro.tenant_id,
            claim_id=siniestro.id,
            target_embedding=foto.embedding_siglip_768,
            threshold=threshold_dec,
        )
        all_matches.extend(photo_matches)

    all_matches.sort(key=lambda item: item.cosine_similarity, reverse=True)
    best_match = all_matches[0] if all_matches else None
    max_similarity = best_match.cosine_similarity if best_match is not None else _ZERO_DEC

    duplicate_detected = best_match is not None and max_similarity >= threshold_dec
    if duplicate_detected and best_match is not None:
        siniestro.flag_sospecha_fraude = True
        siniestro.twin_claim_id = best_match.claim_id

    twin_claim_id = (
        best_match.claim_id if duplicate_detected and best_match is not None else None
    )
    matched_photo_id = (
        best_match.foto_id if duplicate_detected and best_match is not None else None
    )

    return FraudScreeningResult(
        max_cosine_similarity=max_similarity,
        duplicate_detected=duplicate_detected,
        twin_claim_id=twin_claim_id,
        matched_photo_id=matched_photo_id,
        evaluated_photos=len(valid_photos),
        matches=tuple(all_matches),
    )
