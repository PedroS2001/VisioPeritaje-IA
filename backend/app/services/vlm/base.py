"""Contratos base, excepciones tipadas y helpers del plano de inferencia VLM."""

from __future__ import annotations

import json
import math
import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

import httpx
from pydantic import ValidationError

from app.core.config import Settings
from app.models.enums import PieceCode, VlmModelTier
from app.schemas.vision import TokensUsage, VlmPerceptionOutput
from app.services.vlm.sanitizer import SanitizedPromptBundle

_USD_QUANT = Decimal("0.000001")
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
_PHOTO_INDEX_LABEL_RE = re.compile(
    r"^(?:(?:foto(?:graf[ií]a)?|imagen|image|img)[\s_-]*)?(\d+)$",
    re.IGNORECASE,
)

_PIECE_PREFERRED_ANGLES: dict[PieceCode, tuple[str, ...]] = {
    PieceCode.PIEZA_PARAGOLPES_DEL: ("FRONTAL", "DETALLE_DANO", "LATERAL_IZQ", "LATERAL_DER"),
    PieceCode.PIEZA_CAPOT: ("FRONTAL", "DETALLE_DANO", "LATERAL_IZQ", "LATERAL_DER"),
    PieceCode.PIEZA_OPTICA_DEL_IZQ: ("FRONTAL", "DETALLE_DANO", "LATERAL_IZQ", "LATERAL_DER"),
    PieceCode.PIEZA_OPTICA_DEL_DER: ("FRONTAL", "DETALLE_DANO", "LATERAL_IZQ", "LATERAL_DER"),
    PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: ("LATERAL_IZQ", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_PUERTA_DEL_IZQ: ("LATERAL_IZQ", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_PUERTA_TRAS_IZQ: ("LATERAL_IZQ", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_PANEL_TRAS_IZQ: ("LATERAL_IZQ", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_GUARDABARROS_DEL_DER: ("LATERAL_DER", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_PUERTA_DEL_DER: ("LATERAL_DER", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_PUERTA_TRAS_DER: ("LATERAL_DER", "DETALLE_DANO", "FRONTAL"),
    PieceCode.PIEZA_PARAGOLPES_TRAS: ("TRASERA", "DETALLE_DANO"),
}


def quantize_usd(value: Decimal) -> Decimal:
    """Cuantiza montos FinOps en USD a 6 decimales con ROUND_HALF_UP."""
    return value.quantize(_USD_QUANT, rounding=ROUND_HALF_UP)


def build_vlm_http_timeout(settings: Settings) -> httpx.Timeout:
    """Construye timeouts explícitos de conexión y lectura para clientes HTTP VLM."""
    connect_s = settings.vlm_connect_timeout_ms / 1000.0
    read_s = settings.vlm_read_timeout_ms / 1000.0
    return httpx.Timeout(
        connect=connect_s,
        read=read_s,
        write=read_s,
        pool=connect_s,
    )


class VLMProviderError(Exception):
    """Excepción base del plano de proveedores VLM."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "VLM_PROVIDER_ERROR",
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable


class VLMTransientError(VLMProviderError):
    """Error transitorio elegible para reintentos con backoff y Circuit Breaker."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "VLM_TRANSIENT_ERROR",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code, retryable=True)


class VLMRateLimitError(VLMTransientError):
    """Error por límite de tasa (HTTP 429) del proveedor VLM."""

    def __init__(
        self,
        message: str = "Límite de tasa alcanzado en proveedor VLM.",
        *,
        code: str = "VLM_RATE_LIMIT",
        status_code: int | None = 429,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)
        self.retry_after_seconds = retry_after_seconds


class VLMUpstreamServerError(VLMTransientError):
    """Error 5xx del servidor del proveedor VLM."""

    def __init__(
        self,
        message: str = "Error interno del servidor proveedor VLM.",
        *,
        code: str = "VLM_UPSTREAM_SERVER_ERROR",
        status_code: int = 503,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


class VLMTimeoutError(VLMTransientError):
    """Exceso de tiempo de conexión o lectura al invocar el proveedor VLM."""

    def __init__(
        self,
        message: str = "Timeout al esperar respuesta del proveedor VLM.",
        *,
        code: str = "VLM_TIMEOUT",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


class VLMConnectionError(VLMTransientError):
    """Fallo de conectividad o red al contactar el proveedor VLM."""

    def __init__(
        self,
        message: str = "Error de conexión con el proveedor VLM.",
        *,
        code: str = "VLM_CONNECTION_ERROR",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


class VLMPermanentError(VLMProviderError):
    """Error no reintentable por configuración, autenticación o contrato inválido."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "VLM_PERMANENT_ERROR",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code, retryable=False)


class VLMConfigurationError(VLMPermanentError):
    """Falta de credenciales o configuración inválida de proveedor VLM."""

    def __init__(
        self,
        message: str = "Configuración inválida del proveedor VLM.",
        *,
        code: str = "VLM_CONFIG_ERROR",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


class VLMAuthError(VLMPermanentError):
    """Error de autenticación o autorización (HTTP 401/403) en proveedor VLM."""

    def __init__(
        self,
        message: str = "Credenciales inválidas o sin autorización en proveedor VLM.",
        *,
        code: str = "VLM_AUTH_ERROR",
        status_code: int = 401,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


class VLMInvalidResponseError(VLMPermanentError):
    """Respuesta malformada o violación del esquema Pydantic cerrado VlmPerceptionOutput."""

    def __init__(
        self,
        message: str = "La respuesta del proveedor VLM no cumple el esquema esperado.",
        *,
        code: str = "VLM_INVALID_RESPONSE",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


@dataclass(frozen=True, slots=True)
class VLMImageInput:
    """Fotografía WebP normalizada lista para inferencia multimodal."""

    foto_id: UUID | None
    angulo: str
    webp_bytes: bytes
    mime_type: str = "image/webp"


@dataclass(frozen=True, slots=True)
class VLMAnalysisRequest:
    """Entrada canónica desacoplada para cualquier adaptador VLM."""

    claim_id: UUID
    prompt_bundle: SanitizedPromptBundle
    images: tuple[VLMImageInput, ...]
    tier: Literal["TIER_1", "TIER_2"] = "TIER_1"
    budget_piece_hints: tuple[PieceCode, ...] = ()
    onboarding_preexisting_pieces: tuple[PieceCode, ...] = ()
    relato_lower_hints: str = ""


@dataclass(frozen=True, slots=True)
class VLMProviderResult:
    """Salida normalizada de percepción VLM más telemetría FinOps."""

    perception: VlmPerceptionOutput
    vlm_backend: str
    vlm_model_tier: VlmModelTier
    vlm_model_name: str
    latency_ms: int
    tokens_usage: TokensUsage
    estimated_cost_usd: Decimal
    raw_response: dict[str, Any]


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        parsed = float(header_value.strip())
    except ValueError:
        return None
    if not math.isfinite(parsed) or parsed < 0.0:
        return None
    return parsed


def map_http_status_error(response: httpx.Response, *, backend: str) -> VLMProviderError:
    """Traduce códigos HTTP de error de proveedores VLM a excepciones tipadas."""
    status = response.status_code
    if status == 429:
        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
        return VLMRateLimitError(
            f"Proveedor VLM '{backend}' devolvió HTTP 429 (rate limit).",
            status_code=429,
            retry_after_seconds=retry_after,
        )
    if status in (401, 403):
        return VLMAuthError(
            f"Proveedor VLM '{backend}' rechazó autenticación/autorización (HTTP {status}).",
            status_code=status,
        )
    if 500 <= status < 600:
        return VLMUpstreamServerError(
            f"Proveedor VLM '{backend}' devolvió error de servidor HTTP {status}.",
            status_code=status,
        )
    return VLMInvalidResponseError(
        f"Proveedor VLM '{backend}' devolvió error HTTP {status}.",
        status_code=status,
    )


async def post_vlm_json(
    url: str,
    *,
    payload: dict[str, Any],
    headers: dict[str, str] | None,
    settings: Settings,
    backend: str,
    http_client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    """Ejecuta un POST JSON asíncrono con timeouts explícitos y mapeo de errores de red."""
    timeout = build_vlm_http_timeout(settings)
    try:
        if http_client is not None:
            return await http_client.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout,
            )
        async with httpx.AsyncClient(transport=transport, timeout=timeout) as client:
            return await client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException as exc:
        raise VLMTimeoutError(
            f"Timeout al invocar el proveedor VLM '{backend}'.",
        ) from exc
    except httpx.RequestError as exc:
        raise VLMConnectionError(
            f"Error de red al conectar con el proveedor VLM '{backend}'.",
        ) from exc


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extrae un objeto JSON desde texto limpio o bloques Markdown ```json ... ```."""
    if not isinstance(raw_text, str):
        raise VLMInvalidResponseError("La respuesta textual del VLM no es una cadena válida.")

    cleaned = raw_text.strip()
    if not cleaned:
        raise VLMInvalidResponseError("La respuesta textual del VLM está vacía.")

    candidates: list[str] = [cleaned]
    fenced_match = _FENCED_JSON_RE.search(cleaned)
    if fenced_match:
        candidates.insert(0, fenced_match.group(1).strip())

    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace : last_brace + 1].strip())

    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
        raise VLMInvalidResponseError(
            "La salida JSON del VLM debe ser un objeto JSON en el nivel raíz."
        )

    raise VLMInvalidResponseError("No se pudo extraer un objeto JSON válido de la respuesta VLM.")


def resolve_foto_id_for_piece(
    piece: PieceCode,
    photos: Sequence[tuple[UUID | None, str]],
) -> UUID | None:
    """Resuelve determinísticamente la foto más afín al ángulo anatómico de la pieza."""
    preferred_angles = _PIECE_PREFERRED_ANGLES.get(piece, ())
    for angle in preferred_angles:
        for foto_id, foto_angle in photos:
            if foto_id is not None and str(foto_angle).strip().upper() == angle:
                return foto_id
    for foto_id, _ in photos:
        if foto_id is not None:
            return foto_id
    return None


def format_photo_manifest(images: Sequence[VLMImageInput]) -> str:
    """Formatea un manifiesto numerado Imagen N -> foto_siniestro_id | angulo."""
    if not images:
        return ""
    lines = [
        (
            f"- Imagen {idx}: "
            f"foto_siniestro_id={img.foto_id if img.foto_id is not None else f'imagen_{idx}'} | "
            f"angulo={img.angulo}"
        )
        for idx, img in enumerate(images, start=1)
    ]
    return "\n".join(lines)


def _resolve_raw_foto_id(
    raw_fid: Any,
    images: Sequence[VLMImageInput],
) -> str | None:
    """Normaliza foto_siniestro_id validando UUIDs adjuntos o resolviendo índice/ángulo."""
    if raw_fid is None:
        return None
    text = str(raw_fid).strip()
    if not text:
        return None

    valid_ids = {img.foto_id for img in images if img.foto_id is not None}
    try:
        parsed_uuid = UUID(text)
    except (ValueError, TypeError, AttributeError):
        parsed_uuid = None

    if parsed_uuid is not None:
        if images and parsed_uuid not in valid_ids:
            return None
        return str(parsed_uuid)

    if not images:
        return None

    idx_match = _PHOTO_INDEX_LABEL_RE.match(text)
    if idx_match:
        idx = int(idx_match.group(1))
        if 1 <= idx <= len(images) and images[idx - 1].foto_id is not None:
            return str(images[idx - 1].foto_id)

    upper_text = text.upper()
    angle_matches = [
        img.foto_id
        for img in images
        if img.foto_id is not None and img.angulo.strip().upper() == upper_text
    ]
    if len(angle_matches) == 1:
        return str(angle_matches[0])

    return None


def parse_vlm_perception(
    raw_text: str,
    *,
    images: Sequence[VLMImageInput] = (),
) -> VlmPerceptionOutput:
    """Valida estrictamente la salida VLM contra VlmPerceptionOutput (extra='forbid')."""
    payload = extract_json_object(raw_text)
    damages = payload.get("detected_damages")
    if isinstance(damages, list):
        for item in damages:
            if isinstance(item, dict) and "foto_siniestro_id" in item:
                item["foto_siniestro_id"] = _resolve_raw_foto_id(
                    item["foto_siniestro_id"],
                    images,
                )
    try:
        return VlmPerceptionOutput.model_validate(payload)
    except ValidationError as exc:
        raise VLMInvalidResponseError(
            "La salida del VLM viola el contrato cerrado VlmPerceptionOutput "
            f"(campos inválidos o prohibidos: {exc.error_count()} error(es))."
        ) from exc


class VLMProviderInterface(ABC):
    """Interfaz Strategy común para proveedores VLM cloud, locales y mock."""

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Identificador canónico del backend ('gemini', 'local_ollama', 'mock')."""

    @abstractmethod
    async def analyze_damage(self, request: VLMAnalysisRequest) -> VLMProviderResult:
        """Ejecuta inferencia de daños físicos sin ningún cálculo monetario."""

    @abstractmethod
    def estimate_cost_usd(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        tier: Literal["TIER_1", "TIER_2"] | VlmModelTier = "TIER_1",
    ) -> Decimal:
        """Calcula el costo operativo estimado en USD (Decimal ROUND_HALF_UP)."""
