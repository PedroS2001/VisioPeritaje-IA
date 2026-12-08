"""Pruebas del pipeline forense CPU a costo USD 0 (OpenCV, EXIF, ELA, PII y WebP 1024)."""

from __future__ import annotations

import hashlib
import io
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.core.config import Settings
from app.services.forensics import (
    CorruptImageError,
    EmptyPayloadError,
    ForensicsPipeline,
    ForensicsTimeoutError,
    OpticalQualityError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    _load_default_face_cascade,
    create_forensics_pipeline,
)


def _make_structured_scene_rgb(width: int, height: int) -> np.ndarray:
    """Genera una escena sintética nítida y estructurada (paneles, bordes y gradiente)."""
    y_grad = np.linspace(55, 195, height, dtype=np.uint8)[:, None]
    x_grad = np.linspace(45, 175, width, dtype=np.uint8)[None, :]
    img = np.empty((height, width, 3), dtype=np.uint8)
    img[:, :, 0] = (y_grad // 2 + x_grad // 2).astype(np.uint8)
    img[:, :, 1] = ((255 - y_grad) // 3 + x_grad // 2).astype(np.uint8)
    img[:, :, 2] = (y_grad // 2 + 40).astype(np.uint8)

    # Paneles y líneas finas para simular carrocería y bordes nítidos sin ruido aleatorio
    pil_img = Image.fromarray(img, mode="RGB")
    draw = ImageDraw.Draw(pil_img)
    step_x = max(24, width // 16)
    step_y = max(24, height // 12)
    for x in range(step_x, width - step_x, step_x):
        draw.line([(x, height // 6), (x, (5 * height) // 6)], fill=(235, 240, 245), width=3)
    for y in range(step_y, height - step_y, step_y):
        draw.line([(width // 8, y), ((7 * width) // 8, y)], fill=(30, 35, 45), width=3)
    draw.rectangle(
        [width // 4, height // 3, (3 * width) // 4, (2 * height) // 3],
        outline=(250, 220, 90),
        width=6,
    )
    draw.line(
        [(width // 3, height // 3), ((2 * width) // 3, (2 * height) // 3)],
        fill=(255, 80, 60),
        width=5,
    )
    return np.array(pil_img, dtype=np.uint8, copy=True)


def _encode_image(
    rgb: np.ndarray,
    *,
    fmt: str = "JPEG",
    quality: int = 92,
    exif: bytes | None = None,
) -> bytes:
    buf = io.BytesIO()
    pil_img = Image.fromarray(rgb, mode="RGB")
    save_kwargs: dict[str, object] = {"format": fmt}
    if fmt in {"JPEG", "WEBP"}:
        save_kwargs["quality"] = quality
    if exif is not None:
        save_kwargs["exif"] = exif
    pil_img.save(buf, **save_kwargs)
    return buf.getvalue()


def _build_exif_bytes(
    *,
    dt_str: str,
    offset_str: str | None = "+00:00",
    lat: float | None = None,
    lon: float | None = None,
) -> bytes:
    """Construye bytes EXIF reales con IFD Exif (fecha) y GPSInfo usando Pillow."""
    exif = Image.Exif()
    exif[271] = "VisioCam"  # Image Make
    exif[272] = "Inspector-X1"  # Image Model
    exif[306] = dt_str  # Image DateTime

    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[36867] = dt_str  # DateTimeOriginal
    exif_ifd[36868] = dt_str  # DateTimeDigitized
    if offset_str is not None:
        exif_ifd[36881] = offset_str  # OffsetTimeOriginal

    if lat is not None and lon is not None:
        def _to_dms(val: float) -> tuple[Fraction, Fraction, Fraction]:
            abs_val = abs(val)
            deg = int(abs_val)
            rem_min = (abs_val - deg) * 60.0
            minutes = int(rem_min)
            sec_centi = round((rem_min - minutes) * 60.0 * 100)
            return (Fraction(deg, 1), Fraction(minutes, 1), Fraction(sec_centi, 100))

        gps_ifd = exif.get_ifd(0x8825)
        gps_ifd[1] = "N" if lat >= 0 else "S"
        gps_ifd[2] = _to_dms(lat)
        gps_ifd[3] = "E" if lon >= 0 else "W"
        gps_ifd[4] = _to_dms(lon)

    return exif.tobytes()


def test_physical_validation_rejects_empty_oversize_fake_mime_and_corrupt() -> None:
    """Valida rechazo físico inmediato ante payload vacío, >15MB, MIME falso o corrupto."""
    pipeline = create_forensics_pipeline(Settings())

    with pytest.raises(EmptyPayloadError) as empty_exc:
        pipeline.process_image(b"")
    assert empty_exc.value.http_status == 422

    oversized = b"\xff\xd8\xff" + (b"\x00" * (15 * 1024 * 1024 + 1))
    with pytest.raises(PayloadTooLargeError) as large_exc:
        pipeline.process_image(oversized)
    assert large_exc.value.http_status == 413

    fake_jpg_pdf = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    with pytest.raises(UnsupportedMediaTypeError) as mime_exc:
        pipeline.process_image(fake_jpg_pdf)
    assert mime_exc.value.http_status == 422

    corrupt_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF_TRUNCATED_CORRUPT_DATA"
    with pytest.raises(CorruptImageError) as corrupt_exc:
        pipeline.process_image(corrupt_jpg)
    assert corrupt_exc.value.http_status == 422


def test_accepts_jpeg_png_and_webp_formats() -> None:
    """Admite archivos válidos JPEG, PNG y WebP por magic bytes reales."""
    pipeline = create_forensics_pipeline(Settings())
    rgb = _make_structured_scene_rgb(800, 600)

    for fmt, expected_mime in (
        ("JPEG", "image/jpeg"),
        ("PNG", "image/png"),
        ("WEBP", "image/webp"),
    ):
        raw = _encode_image(rgb, fmt=fmt, quality=92)
        result = pipeline.process_image(raw)
        assert result.validacion_forense_ok is True
        assert result.mime_type == expected_mime
        assert result.normalized_width == 1024
        assert result.normalized_height == 1024


def test_exc01_rejects_blurry_and_dark_images_fast_at_zero_cost() -> None:
    """EXC-01 rechaza fotos borrosas u oscuras con código 422 en < 50 ms."""
    pipeline = create_forensics_pipeline(Settings())

    # 1. Foto borrosa (desenfoque gaussiano fuerte sobre escena nítida)
    sharp = _make_structured_scene_rgb(640, 480)
    blurry = cv2.GaussianBlur(sharp, (35, 35), 12.0)
    blurry_bytes = _encode_image(blurry, fmt="JPEG", quality=90)

    t0 = time.perf_counter()
    with pytest.raises(OpticalQualityError) as blurry_exc:
        pipeline.process_image(blurry_bytes)
    blurry_ms = (time.perf_counter() - t0) * 1000.0
    assert blurry_exc.value.http_status == 422
    assert blurry_exc.value.reason == "blurry"
    assert blurry_exc.value.details["exception_code"] == "EXC-01"
    assert blurry_ms < 50.0

    # 2. Foto oscura (brillo medio <= 30) con textura leve para aislar motivo "dark"
    dark = np.full((480, 640, 3), 12, dtype=np.uint8)
    dark[::4, ::4, :] = 28
    dark_bytes = _encode_image(dark, fmt="PNG")

    t1 = time.perf_counter()
    with pytest.raises(OpticalQualityError) as dark_exc:
        pipeline.process_image(dark_bytes)
    dark_ms = (time.perf_counter() - t1) * 1000.0
    assert dark_exc.value.http_status == 422
    assert dark_exc.value.reason == "dark"
    assert dark_ms < 50.0


def test_sharp_4k_normalizes_to_letterboxed_webp_under_450kb_and_800ms() -> None:
    """Foto 4K nítida normaliza a WebP 1024x1024 < 450 KB en menos de 800 ms."""
    pipeline = create_forensics_pipeline(Settings())
    rgb_4k = _make_structured_scene_rgb(3840, 2160)
    raw_4k = _encode_image(rgb_4k, fmt="JPEG", quality=92)
    expected_sha = hashlib.sha256(raw_4k).hexdigest()

    result = pipeline.process_image(raw_4k)

    assert result.validacion_forense_ok is True
    assert result.sha256_raw == expected_sha
    assert result.server_timestamp_utc.tzinfo == UTC
    assert result.original_width == 3840
    assert result.original_height == 2160
    assert result.varianza_laplaciano > Decimal("100.0000")
    assert result.brillo_medio > Decimal("30.0000")
    assert result.tamano_bytes_webp < 450 * 1024
    assert result.processing_time_ms < 800.0

    # Verificar WebP resultante 1024x1024, letterbox 16:9 (franjas negras) y sin EXIF
    with Image.open(io.BytesIO(result.webp_bytes)) as webp_img:
        assert webp_img.format == "WEBP"
        assert webp_img.size == (1024, 1024)
        assert len(webp_img.getexif()) == 0
        arr = np.asarray(webp_img.convert("RGB"))
        assert arr[:100, :, :].max() < 10
        assert arr[-100:, :, :].max() < 10
        assert arr[512, :, :].mean() > 30


def test_exif_extraction_and_exc02_alerts() -> None:
    """Extrae fecha/GPS EXIF reales y dispara EXC-02 solo ante incoherencias."""
    pipeline = create_forensics_pipeline(Settings())
    rgb = _make_structured_scene_rgb(800, 600)
    server_now = datetime(2026, 12, 8, 18, 0, 0, tzinfo=UTC)
    occurrence_dt = server_now - timedelta(days=1)
    report_dt = server_now - timedelta(hours=2)

    # 1. EXIF coherente (Obelisco Buenos Aires: -34.603722, -58.381592)
    coherent_exif = _build_exif_bytes(
        dt_str="2026:12:08 15:00:00",
        offset_str="+00:00",
        lat=-34.603722,
        lon=-58.381592,
    )
    coherent_jpg = _encode_image(rgb, fmt="JPEG", exif=coherent_exif)
    res_ok = pipeline.process_image(
        coherent_jpg,
        claim_occurrence_date=occurrence_dt,
        claim_report_date=report_dt,
        declared_lat=Decimal("-34.608000"),
        declared_lon=Decimal("-58.375000"),
        server_timestamp_utc=server_now,
    )
    assert res_ok.alerta_exif is False
    assert res_ok.exif_fecha_captura == datetime(2026, 12, 8, 15, 0, 0, tzinfo=UTC)
    assert res_ok.exif_lat is not None and abs(res_ok.exif_lat - Decimal("-34.603722")) < Decimal(
        "0.001"
    )
    assert res_ok.exif_lon is not None and abs(res_ok.exif_lon - Decimal("-58.381592")) < Decimal(
        "0.001"
    )
    assert res_ok.exif_metadata_json["has_exif"] is True
    assert res_ok.exif_metadata_json["alert_reasons"] == []

    # 2. Fecha posterior a la denuncia (EXC-02 -> admite foto pero marca alerta_exif=True)
    after_report_exif = _build_exif_bytes(
        dt_str="2026:12:08 17:30:00",
        offset_str="+00:00",
        lat=-34.603722,
        lon=-58.381592,
    )
    res_late = pipeline.process_image(
        _encode_image(rgb, fmt="JPEG", exif=after_report_exif),
        claim_occurrence_date=occurrence_dt,
        claim_report_date=report_dt,
        declared_lat=-34.603722,
        declared_lon=-58.381592,
        server_timestamp_utc=server_now,
    )
    assert res_late.validacion_forense_ok is True
    assert res_late.alerta_exif is True
    assert "EXIF_DATE_AFTER_REPORT" in res_late.exif_metadata_json["alert_reasons"]

    # 3. GPS a > 50 km (Córdoba -31.4201, -64.1888 vs. Buenos Aires -34.6037, -58.3816)
    far_gps_exif = _build_exif_bytes(
        dt_str="2026:12:08 15:00:00",
        offset_str="+00:00",
        lat=-31.420100,
        lon=-64.188800,
    )
    res_far = pipeline.process_image(
        _encode_image(rgb, fmt="JPEG", exif=far_gps_exif),
        claim_occurrence_date=occurrence_dt,
        claim_report_date=report_dt,
        declared_lat=-34.603722,
        declared_lon=-58.381592,
        server_timestamp_utc=server_now,
    )
    assert res_far.validacion_forense_ok is True
    assert res_far.alerta_exif is True
    assert "EXIF_GPS_DISTANCE_EXCEEDED" in res_far.exif_metadata_json["alert_reasons"]
    assert res_far.exif_metadata_json["gps_distance_km"] > 50.0

    # 4. WebP sin EXIF (escenario Canvas API cliente): no dispara falsa alerta EXIF
    webp_no_exif = _encode_image(rgb, fmt="WEBP", quality=85)
    res_webp = pipeline.process_image(
        webp_no_exif,
        claim_occurrence_date=occurrence_dt,
        claim_report_date=report_dt,
        server_timestamp_utc=server_now,
    )
    assert res_webp.alerta_exif is False
    assert res_webp.exif_metadata_json["has_exif"] is False


def test_ela_distinguishes_clean_image_from_local_tampering() -> None:
    """ELA arroja score bajo en imagen uniforme y alerta alta ante parche sintético pegado."""
    pipeline = create_forensics_pipeline(Settings())
    clean_rgb = _make_structured_scene_rgb(800, 600)
    clean_jpeg = _encode_image(clean_rgb, fmt="JPEG", quality=92)
    clean_res = pipeline.process_image(clean_jpeg)
    assert clean_res.ela_score >= Decimal("0.0000")
    assert clean_res.alerta_ela is False

    # Simular inpainting/pegado local sobre fondo JPEG muy comprimido (calidad 45)
    low_q_jpeg = _encode_image(clean_rgb, fmt="JPEG", quality=45)
    with Image.open(io.BytesIO(low_q_jpeg)) as base_img:
        tampered = np.asarray(base_img.convert("RGB"), dtype=np.uint8).copy()

    # Inyectar un parche sintético de alto contraste en una celda localizada (100x100)
    patch = np.zeros((100, 100, 3), dtype=np.uint8)
    patch[::2, ::2, :] = [255, 40, 220]
    patch[1::2, 1::2, :] = [20, 255, 240]
    tampered[200:300, 300:400] = patch
    tampered_bytes = _encode_image(tampered, fmt="PNG")

    tampered_res = pipeline.process_image(tampered_bytes)
    assert tampered_res.ela_score > clean_res.ela_score
    assert tampered_res.alerta_ela is True


def test_pii_face_blur_anonymizes_detected_roi_only() -> None:
    """Ley 25.326: difumina rostros detectados preservando el resto de la escena vehicular."""
    cascade = _load_default_face_cascade()
    assert not cascade.empty()

    rgb = _make_structured_scene_rgb(1024, 1024)
    # Inyectar patrón de alta frecuencia dentro y fuera del ROI del rostro simulado
    for x in range(420, 560, 4):
        rgb[420:560, x : x + 2] = (250, 250, 250)
    for x in range(60, 200, 4):
        rgb[60:200, x : x + 2] = (250, 250, 250)

    raw_png = _encode_image(rgb, fmt="PNG")

    pipeline_no_faces = ForensicsPipeline(face_detector=lambda _gray: ())
    pipeline_one_face = ForensicsPipeline(face_detector=lambda _gray: ((420, 420, 140, 140),))

    res_orig = pipeline_no_faces.process_image(raw_png)
    res_blur = pipeline_one_face.process_image(raw_png)

    assert res_orig.pii_rostros_difuminados == 0
    assert res_blur.pii_rostros_difuminados == 1

    with Image.open(io.BytesIO(res_orig.webp_bytes)) as orig_webp:
        orig_arr = np.asarray(orig_webp.convert("RGB"))
    with Image.open(io.BytesIO(res_blur.webp_bytes)) as blur_webp:
        blur_arr = np.asarray(blur_webp.convert("RGB"))

    orig_roi_var = cv2.Laplacian(
        cv2.cvtColor(orig_arr[430:550, 430:550], cv2.COLOR_RGB2GRAY), cv2.CV_64F
    ).var()
    blur_roi_var = cv2.Laplacian(
        cv2.cvtColor(blur_arr[430:550, 430:550], cv2.COLOR_RGB2GRAY), cv2.CV_64F
    ).var()
    assert blur_roi_var < orig_roi_var * 0.1

    # Fuera del ROI del rostro (esquina superior izquierda), la imagen se mantiene nítida
    outside_diff = np.abs(
        orig_arr[60:200, 60:200].astype(np.int16) - blur_arr[60:200, 60:200].astype(np.int16)
    ).mean()
    assert outside_diff < 1.0


async def test_async_execution_and_hard_timeout() -> None:
    """process_image_async ejecuta en worker thread y respeta el timeout duro (800 ms)."""
    rgb = _make_structured_scene_rgb(800, 600)
    raw = _encode_image(rgb, fmt="JPEG", quality=92)

    fast_pipeline = create_forensics_pipeline(Settings())
    res = await fast_pipeline.process_image_async(raw)
    assert res.validacion_forense_ok is True

    def slow_detector(_gray: np.ndarray) -> tuple[()]:
        time.sleep(0.15)
        return ()

    slow_pipeline = ForensicsPipeline(timeout_ms=50, face_detector=slow_detector)
    with pytest.raises(ForensicsTimeoutError) as timeout_exc:
        await slow_pipeline.process_image_async(raw)
    assert timeout_exc.value.http_status == 422
