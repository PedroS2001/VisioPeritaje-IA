"""Pipeline forense determinístico en CPU a costo USD 0 (OpenCV, EXIF, ELA, SHA-256 y WebP)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import math
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any

import cv2
import exifread
import numpy as np
from fastapi import Request
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings, get_settings

FaceBox = tuple[int, int, int, int]
FaceDetector = Callable[[np.ndarray], Sequence[FaceBox]]

_QUANT_4 = Decimal("0.0001")
_QUANT_6 = Decimal("0.000001")
_EXIF_DT_FORMAT = "%Y:%m:%d %H:%M:%S"
_OFFSET_RE = re.compile(r"^([+-])(\d{2}):(\d{2})$")
_EARTH_RADIUS_KM = 6371.0088


class ForensicsError(Exception):
    """Error base del pipeline forense determinístico."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "FORENSICS_ERROR",
        http_status: int = 422,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}


class EmptyPayloadError(ForensicsError):
    """El archivo binario recibido está vacío."""

    def __init__(self, message: str = "El archivo de imagen está vacío.") -> None:
        super().__init__(message, code="EMPTY_IMAGE_PAYLOAD", http_status=422)


class PayloadTooLargeError(ForensicsError):
    """El archivo supera el límite físico permitido por el gateway."""

    def __init__(self, size_bytes: int, max_bytes: int) -> None:
        max_mb = round(max_bytes / (1024 * 1024), 2)
        super().__init__(
            f"La imagen excede el tamaño máximo permitido de {max_mb} MB.",
            code="PAYLOAD_TOO_LARGE",
            http_status=413,
            details={"size_bytes": size_bytes, "max_bytes": max_bytes},
        )


class UnsupportedMediaTypeError(ForensicsError):
    """Los magic bytes no corresponden a JPEG, PNG ni WebP."""

    def __init__(
        self,
        message: str = "Formato de imagen no soportado. Solo se admiten JPEG, PNG o WebP.",
    ) -> None:
        super().__init__(message, code="UNSUPPORTED_IMAGE_FORMAT", http_status=422)


class CorruptImageError(ForensicsError):
    """La imagen está corrupta, truncada o supera el límite seguro de píxeles."""

    def __init__(
        self,
        message: str = "No se pudo decodificar la imagen; el archivo está corrupto o es inválido.",
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code="CORRUPT_IMAGE", http_status=422, details=details)


class OpticalQualityError(ForensicsError):
    """Rechazo determinístico EXC-01 por imagen borrosa u oscura a costo USD 0."""

    def __init__(
        self,
        *,
        reason: str,
        laplacian_variance: float,
        mean_brightness: float,
        laplacian_threshold: float,
        brightness_threshold: float,
    ) -> None:
        if reason == "blurry_and_dark":
            msg = (
                "La fotografía está borrosa y demasiado oscura (EXC-01). "
                "Enfoque la pieza dañada con buena iluminación y vuelva a capturar."
            )
        elif reason == "blurry":
            msg = (
                "La fotografía está desenfocada o movida (EXC-01). "
                "Mantenga firme el dispositivo, enfoque el daño y repita la toma."
            )
        else:
            msg = (
                "La fotografía está demasiado oscura (EXC-01). "
                "Encienda el flash o mejore la iluminación del vehículo y repita la toma."
            )
        super().__init__(
            msg,
            code="EXC_01_OPTICAL_QUALITY",
            http_status=422,
            details={
                "exception_code": "EXC-01",
                "reason": reason,
                "laplacian_variance": round(laplacian_variance, 4),
                "laplacian_threshold": laplacian_threshold,
                "mean_brightness": round(mean_brightness, 4),
                "brightness_threshold": brightness_threshold,
            },
        )
        self.reason = reason


class ForensicsTimeoutError(ForensicsError):
    """El procesamiento forense superó el presupuesto duro de latencia."""

    def __init__(self, timeout_ms: int, elapsed_ms: float) -> None:
        super().__init__(
            "El análisis forense de la imagen superó el tiempo máximo permitido.",
            code="FORENSICS_TIMEOUT",
            http_status=422,
            details={
                "timeout_ms": timeout_ms,
                "elapsed_ms": round(elapsed_ms, 2),
            },
        )


@dataclass(frozen=True, slots=True)
class ForensicAnalysisResult:
    """Resultado completo del pipeline forense alineado con el modelo FotoSiniestro."""

    mime_type: str
    raw_extension: str
    tamano_bytes_raw: int
    tamano_bytes_webp: int
    sha256_raw: str
    sha256_webp: str
    server_timestamp_utc: datetime
    original_width: int
    original_height: int
    normalized_width: int
    normalized_height: int
    varianza_laplaciano: Decimal
    brillo_medio: Decimal
    ela_score: Decimal
    validacion_forense_ok: bool
    alerta_exif: bool
    alerta_ela: bool
    exif_fecha_captura: datetime | None
    exif_lat: Decimal | None
    exif_lon: Decimal | None
    exif_metadata_json: dict[str, Any] = field(default_factory=dict)
    pii_rostros_difuminados: int = 0
    webp_bytes: bytes = b""
    processing_time_ms: float = 0.0


def detect_image_magic(data: bytes) -> tuple[str, str, str]:
    """Detecta tipo real de imagen mediante magic bytes (MIME, extensión, formato PIL)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg", "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png", "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp", "WEBP"
    raise UnsupportedMediaTypeError()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcula distancia geodésica aproximada en kilómetros usando la fórmula de Haversine."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return _EARTH_RADIUS_KM * c


def _quantize_decimal(value: float, quantum: Decimal) -> Decimal:
    return Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)


def _normalize_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_offset(offset_raw: str | None) -> timezone:
    if not offset_raw:
        return UTC
    match = _OFFSET_RE.match(offset_raw.strip())
    if not match:
        return UTC
    sign_str, hours_str, mins_str = match.groups()
    hours = int(hours_str)
    mins = int(mins_str)
    if hours > 23 or mins > 59:
        return UTC
    delta = timedelta(hours=hours, minutes=mins)
    return timezone(-delta if sign_str == "-" else delta)


def _ratio_to_float(ratio: Any) -> float | None:
    try:
        num = float(ratio.num)
        den = float(ratio.den)
    except AttributeError:
        return None
    if den == 0.0:
        return None
    return num / den


def _parse_gps_coordinate(values: Any, ref: str, *, max_abs: float) -> Decimal | None:
    if not isinstance(values, Sequence) or len(values) < 3:
        return None
    deg = _ratio_to_float(values[0])
    minutes = _ratio_to_float(values[1])
    seconds = _ratio_to_float(values[2])
    if deg is None or minutes is None or seconds is None:
        return None
    decimal_deg = abs(deg) + (abs(minutes) / 60.0) + (abs(seconds) / 3600.0)
    clean_ref = ref.strip().upper()
    if clean_ref in {"S", "W"}:
        decimal_deg = -decimal_deg
    elif clean_ref not in {"N", "E"}:
        return None
    if not (-max_abs <= decimal_deg <= max_abs):
        return None
    return _quantize_decimal(decimal_deg, _QUANT_6)


def _clean_exif_text(tags: dict[str, Any], key: str, max_len: int = 80) -> str | None:
    raw = tags.get(key)
    if raw is None:
        return None
    text = str(raw).replace("\x00", "").strip()
    if not text:
        return None
    return text[:max_len]


@lru_cache(maxsize=1)
def _load_default_face_cascade() -> cv2.CascadeClassifier:
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(cascade_path)
    if cascade.empty():
        raise RuntimeError(f"No se pudo cargar Haar Cascade de rostros en '{cascade_path}'.")
    return cascade


def _detect_faces_haar(gray_canvas: np.ndarray) -> Sequence[FaceBox]:
    cascade = _load_default_face_cascade()
    faces = cascade.detectMultiScale(
        gray_canvas,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(30, 30),
    )
    if faces is None or len(faces) == 0:
        return ()
    return tuple((int(x), int(y), int(w), int(h)) for x, y, w, h in faces)


class ForensicsPipeline:
    """Pipeline determinístico en CPU para validación óptica, EXIF, ELA, PII y WebP 1024."""

    def __init__(
        self,
        *,
        max_upload_size_mb: int = 15,
        laplacian_threshold: float = 100.0,
        brightness_threshold: float = 30.0,
        timeout_ms: int = 800,
        exif_max_distance_km: float = 50.0,
        ela_alert_threshold: float = 25.0,
        webp_size: int = 1024,
        webp_quality: int = 85,
        max_pixels: int = 40_000_000,
        face_detector: FaceDetector | None = None,
    ) -> None:
        self.max_upload_size_bytes = max_upload_size_mb * 1024 * 1024
        self.laplacian_threshold = laplacian_threshold
        self.brightness_threshold = brightness_threshold
        self.timeout_ms = timeout_ms
        self.exif_max_distance_km = exif_max_distance_km
        self.ela_alert_threshold = ela_alert_threshold
        self.webp_size = webp_size
        self.webp_quality = webp_quality
        self.max_pixels = max_pixels
        self._face_detector: FaceDetector = face_detector or _detect_faces_haar
        if face_detector is None:
            _load_default_face_cascade()

    def _check_deadline(self, start_perf: float) -> None:
        elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
        if elapsed_ms > self.timeout_ms:
            raise ForensicsTimeoutError(self.timeout_ms, elapsed_ms)

    def _decode_rgb(self, data: bytes, expected_pil_format: str) -> tuple[np.ndarray, int, int]:
        try:
            with Image.open(io.BytesIO(data)) as img:
                if img.format != expected_pil_format:
                    raise CorruptImageError(
                        "La cabecera interna de la imagen no coincide con sus magic bytes."
                    )
                width, height = img.size
                if width <= 0 or height <= 0:
                    raise CorruptImageError("Dimensiones de imagen inválidas.")
                if width * height > self.max_pixels:
                    raise CorruptImageError(
                        "La resolución de la imagen excede el límite seguro de memoria.",
                        details={"width": width, "height": height, "max_pixels": self.max_pixels},
                    )
                img.load()
                try:
                    transposed = ImageOps.exif_transpose(img)
                except Exception:
                    transposed = img
                rgb_img = transposed.convert("RGB") if transposed.mode != "RGB" else transposed
                orig_w, orig_h = rgb_img.size
                rgb_array = np.asarray(rgb_img, dtype=np.uint8)
                return rgb_array, orig_w, orig_h
        except ForensicsError:
            raise
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            raise CorruptImageError() from exc

    def _validate_optical_quality(self, rgb_array: np.ndarray) -> tuple[float, float]:
        gray = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2GRAY)
        mean_brightness = float(cv2.mean(gray)[0])
        laplacian = cv2.Laplacian(gray, cv2.CV_64F)
        _, std_lap = cv2.meanStdDev(laplacian)
        laplacian_var = float(std_lap[0, 0] ** 2)

        is_blurry = laplacian_var <= self.laplacian_threshold
        is_dark = mean_brightness <= self.brightness_threshold
        if is_blurry and is_dark:
            reason = "blurry_and_dark"
        elif is_blurry:
            reason = "blurry"
        elif is_dark:
            reason = "dark"
        else:
            return laplacian_var, mean_brightness

        raise OpticalQualityError(
            reason=reason,
            laplacian_variance=laplacian_var,
            mean_brightness=mean_brightness,
            laplacian_threshold=self.laplacian_threshold,
            brightness_threshold=self.brightness_threshold,
        )

    def _extract_exif_and_alerts(
        self,
        data: bytes,
        *,
        server_ts_utc: datetime,
        claim_report_date: datetime | None,
        claim_occurrence_date: datetime | None,
        declared_lat: Decimal | float | None,
        declared_lon: Decimal | float | None,
    ) -> tuple[bool, datetime | None, Decimal | None, Decimal | None, dict[str, Any]]:
        tags: dict[str, Any] = {}
        try:
            tags = exifread.process_file(io.BytesIO(data), details=False, strict=False)
        except Exception:
            tags = {}

        has_exif = bool(tags)
        datetime_raw: str | None = None
        offset_raw: str | None = None
        for dt_key, off_key in (
            ("EXIF DateTimeOriginal", "EXIF OffsetTimeOriginal"),
            ("EXIF DateTimeDigitized", "EXIF OffsetTimeDigitized"),
            ("Image DateTime", "EXIF OffsetTime"),
        ):
            candidate = _clean_exif_text(tags, dt_key, max_len=32)
            if candidate and not candidate.startswith("0000:00:00"):
                datetime_raw = candidate
                offset_raw = _clean_exif_text(tags, off_key, max_len=16)
                break

        capture_dt: datetime | None = None
        if datetime_raw:
            try:
                parsed_naive = datetime.strptime(datetime_raw, _EXIF_DT_FORMAT)
                tz = _parse_offset(offset_raw)
                capture_dt = parsed_naive.replace(tzinfo=tz).astimezone(UTC)
            except ValueError:
                capture_dt = None

        lat_tag = tags.get("GPS GPSLatitude")
        lat_ref = _clean_exif_text(tags, "GPS GPSLatitudeRef", max_len=4) or ""
        lon_tag = tags.get("GPS GPSLongitude")
        lon_ref = _clean_exif_text(tags, "GPS GPSLongitudeRef", max_len=4) or ""

        exif_lat = (
            _parse_gps_coordinate(lat_tag.values, lat_ref, max_abs=90.0)
            if lat_tag is not None
            else None
        )
        exif_lon = (
            _parse_gps_coordinate(lon_tag.values, lon_ref, max_abs=180.0)
            if lon_tag is not None
            else None
        )
        if exif_lat is None or exif_lon is None:
            exif_lat = None
            exif_lon = None

        alert_reasons: list[str] = []
        report_utc = _normalize_utc(claim_report_date)
        occurrence_utc = _normalize_utc(claim_occurrence_date)

        if capture_dt is not None:
            if report_utc is not None and capture_dt > report_utc:
                alert_reasons.append("EXIF_DATE_AFTER_REPORT")
            if capture_dt > server_ts_utc + timedelta(minutes=5):
                alert_reasons.append("EXIF_DATE_IN_FUTURE")
            if occurrence_utc is not None and capture_dt < occurrence_utc - timedelta(minutes=5):
                alert_reasons.append("EXIF_DATE_BEFORE_OCCURRENCE")

        gps_distance_km: float | None = None
        if (
            exif_lat is not None
            and exif_lon is not None
            and declared_lat is not None
            and declared_lon is not None
        ):
            gps_distance_km = round(
                haversine_km(
                    float(exif_lat),
                    float(exif_lon),
                    float(declared_lat),
                    float(declared_lon),
                ),
                3,
            )
            if gps_distance_km > self.exif_max_distance_km:
                alert_reasons.append("EXIF_GPS_DISTANCE_EXCEEDED")

        metadata_json: dict[str, Any] = {
            "has_exif": has_exif,
            "has_gps": exif_lat is not None and exif_lon is not None,
            "camera_make": _clean_exif_text(tags, "Image Make"),
            "camera_model": _clean_exif_text(tags, "Image Model"),
            "software": _clean_exif_text(tags, "Image Software"),
            "datetime_original_raw": datetime_raw,
            "gps_distance_km": gps_distance_km,
            "alert_reasons": alert_reasons,
        }
        return bool(alert_reasons), capture_dt, exif_lat, exif_lon, metadata_json

    def _compute_ela(self, rgb_array: np.ndarray) -> tuple[Decimal, bool]:
        h, w = rgb_array.shape[:2]
        max_dim = max(h, w)
        if max_dim > 1024:
            scale = 1024.0 / max_dim
            sample_rgb = cv2.resize(
                rgb_array,
                (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                interpolation=cv2.INTER_AREA,
            )
        else:
            sample_rgb = rgb_array

        buf = io.BytesIO()
        Image.fromarray(sample_rgb, mode="RGB").save(buf, format="JPEG", quality=90)
        buf.seek(0)
        with Image.open(buf) as recomp_img:
            recomp_rgb = np.asarray(recomp_img.convert("RGB"), dtype=np.float32)

        orig_f32 = sample_rgb.astype(np.float32)
        diff_map = np.abs(orig_f32 - recomp_rgb).mean(axis=2)

        sh, sw = diff_map.shape
        n_rows = min(16, max(1, sh // 8 or 1))
        n_cols = min(16, max(1, sw // 8 or 1))
        tile_means = [
            float(tile.mean())
            for row_strip in np.array_split(diff_map, n_rows, axis=0)
            for tile in np.array_split(row_strip, n_cols, axis=1)
            if tile.size > 0
        ]

        global_mean = float(diff_map.mean())
        tile_median = float(np.median(tile_means)) if tile_means else global_mean
        tile_max = float(np.max(tile_means)) if tile_means else global_mean
        localized_delta = max(0.0, tile_max - tile_median)

        ela_raw = min(100.0, 0.5 * global_mean + 2.0 * localized_delta)
        ela_score = _quantize_decimal(ela_raw, _QUANT_4)
        return ela_score, ela_raw >= self.ela_alert_threshold

    def _normalize_and_blur_pii(self, rgb_array: np.ndarray) -> tuple[bytes, int]:
        orig_h, orig_w = rgb_array.shape[:2]
        target = self.webp_size
        scale = min(target / orig_w, target / orig_h)
        new_w = max(1, min(target, int(round(orig_w * scale))))
        new_h = max(1, min(target, int(round(orig_h * scale))))

        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
        resized = cv2.resize(rgb_array, (new_w, new_h), interpolation=interp)

        canvas = np.zeros((target, target, 3), dtype=np.uint8)
        offset_x = (target - new_w) // 2
        offset_y = (target - new_h) // 2
        canvas[offset_y : offset_y + new_h, offset_x : offset_x + new_w] = resized

        gray_canvas = cv2.cvtColor(canvas, cv2.COLOR_RGB2GRAY)
        faces = self._face_detector(gray_canvas)
        blurred_count = 0
        for x, y, w, h in faces:
            if w <= 0 or h <= 0:
                continue
            pad_x = max(1, int(w * 0.1))
            pad_y = max(1, int(h * 0.1))
            x1 = max(0, int(x) - pad_x)
            y1 = max(0, int(y) - pad_y)
            x2 = min(target, int(x + w) + pad_x)
            y2 = min(target, int(y + h) + pad_y)
            roi = canvas[y1:y2, x1:x2]
            if roi.size == 0:
                continue
            kernel = max(31, (min(x2 - x1, y2 - y1) // 2) | 1)
            canvas[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (kernel, kernel), 0)
            blurred_count += 1

        out_buf = io.BytesIO()
        Image.fromarray(canvas, mode="RGB").save(
            out_buf,
            format="WEBP",
            quality=self.webp_quality,
            method=4,
        )
        return out_buf.getvalue(), blurred_count

    def process_image(
        self,
        data: bytes,
        *,
        claim_report_date: datetime | None = None,
        claim_occurrence_date: datetime | None = None,
        declared_lat: Decimal | float | None = None,
        declared_lon: Decimal | float | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> ForensicAnalysisResult:
        """Ejecuta el pipeline forense completo en CPU sin consumir tokens de IA."""
        start_perf = time.perf_counter()

        if not isinstance(data, (bytes, bytearray, memoryview)) or len(data) == 0:
            raise EmptyPayloadError()
        raw_bytes = bytes(data)
        tamano_raw = len(raw_bytes)
        if tamano_raw > self.max_upload_size_bytes:
            raise PayloadTooLargeError(tamano_raw, self.max_upload_size_bytes)

        mime_type, raw_ext, expected_pil_format = detect_image_magic(raw_bytes)
        sha256_raw = hashlib.sha256(raw_bytes).hexdigest()
        ts_utc = _normalize_utc(server_timestamp_utc) or datetime.now(UTC)

        rgb_array, orig_w, orig_h = self._decode_rgb(raw_bytes, expected_pil_format)
        self._check_deadline(start_perf)

        laplacian_var, mean_brightness = self._validate_optical_quality(rgb_array)
        self._check_deadline(start_perf)

        alerta_exif, exif_dt, exif_lat, exif_lon, exif_meta = self._extract_exif_and_alerts(
            raw_bytes,
            server_ts_utc=ts_utc,
            claim_report_date=claim_report_date,
            claim_occurrence_date=claim_occurrence_date,
            declared_lat=declared_lat,
            declared_lon=declared_lon,
        )
        self._check_deadline(start_perf)

        ela_score, alerta_ela = self._compute_ela(rgb_array)
        self._check_deadline(start_perf)

        webp_bytes, blurred_faces = self._normalize_and_blur_pii(rgb_array)
        self._check_deadline(start_perf)

        elapsed_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        sha256_webp = hashlib.sha256(webp_bytes).hexdigest()

        return ForensicAnalysisResult(
            mime_type=mime_type,
            raw_extension=raw_ext,
            tamano_bytes_raw=tamano_raw,
            tamano_bytes_webp=len(webp_bytes),
            sha256_raw=sha256_raw,
            sha256_webp=sha256_webp,
            server_timestamp_utc=ts_utc,
            original_width=orig_w,
            original_height=orig_h,
            normalized_width=self.webp_size,
            normalized_height=self.webp_size,
            varianza_laplaciano=_quantize_decimal(laplacian_var, _QUANT_4),
            brillo_medio=_quantize_decimal(mean_brightness, _QUANT_4),
            ela_score=ela_score,
            validacion_forense_ok=True,
            alerta_exif=alerta_exif,
            alerta_ela=alerta_ela,
            exif_fecha_captura=exif_dt,
            exif_lat=exif_lat,
            exif_lon=exif_lon,
            exif_metadata_json=exif_meta,
            pii_rostros_difuminados=blurred_faces,
            webp_bytes=webp_bytes,
            processing_time_ms=elapsed_ms,
        )

    async def process_image_async(
        self,
        data: bytes,
        *,
        claim_report_date: datetime | None = None,
        claim_occurrence_date: datetime | None = None,
        declared_lat: Decimal | float | None = None,
        declared_lon: Decimal | float | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> ForensicAnalysisResult:
        """Ejecuta el pipeline CPU en un worker thread con timeout duro configurable."""
        start_perf = time.perf_counter()
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    self.process_image,
                    data,
                    claim_report_date=claim_report_date,
                    claim_occurrence_date=claim_occurrence_date,
                    declared_lat=declared_lat,
                    declared_lon=declared_lon,
                    server_timestamp_utc=server_timestamp_utc,
                ),
                timeout=self.timeout_ms / 1000.0,
            )
        except TimeoutError as exc:
            elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
            raise ForensicsTimeoutError(self.timeout_ms, elapsed_ms) from exc


def create_forensics_pipeline(settings: Settings | None = None) -> ForensicsPipeline:
    """Instancia el ForensicsPipeline usando parámetros 12-Factor de Settings."""
    cfg = settings or get_settings()
    return ForensicsPipeline(
        max_upload_size_mb=cfg.max_upload_size_mb,
        laplacian_threshold=cfg.forensics_laplacian_threshold,
        brightness_threshold=cfg.forensics_brightness_threshold,
        timeout_ms=cfg.forensics_timeout_ms,
        exif_max_distance_km=cfg.forensics_exif_max_distance_km,
        ela_alert_threshold=cfg.forensics_ela_alert_threshold,
        webp_size=cfg.forensics_webp_size,
        webp_quality=cfg.forensics_webp_quality,
        max_pixels=cfg.forensics_max_pixels,
    )


def get_forensics_pipeline(request: Request) -> ForensicsPipeline:
    """Dependencia FastAPI que resuelve el ForensicsPipeline desde app.state."""
    pipeline: ForensicsPipeline | None = getattr(request.app.state, "forensics_pipeline", None)
    if pipeline is None:
        settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
        pipeline = create_forensics_pipeline(settings)
        request.app.state.forensics_pipeline = pipeline
    return pipeline
