"""Pruebas de endpoints de siniestros, RBAC, upload-pack forense y recuperación de evidencia."""

from __future__ import annotations

import hashlib
import io
import json
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import cv2
import httpx
import numpy as np
from PIL import Image, ImageDraw
from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AnguloFoto,
    DictamenPericialIA,
    FotoSiniestro,
    FranquiciaTipo,
    LiquidacionEstado,
    LiquidacionOficial,
    PieceCode,
    Poliza,
    PolizaEstado,
    Siniestro,
    SiniestroEstado,
    TechnicalAction,
    Tenant,
    User,
    UserRole,
    Vehiculo,
    VlmModelTier,
)
from app.seeds.seed_data import CASE_1_ID, seed_demo_data


def _make_sharp_scene_jpeg(
    *,
    width: int = 1280,
    height: int = 720,
    exif: bytes | None = None,
) -> bytes:
    """Genera una imagen JPEG nítida y bien iluminada que supera Laplaciano > 100."""
    y_grad = np.linspace(60, 190, height, dtype=np.uint8)[:, None]
    x_grad = np.linspace(50, 180, width, dtype=np.uint8)[None, :]
    img = np.empty((height, width, 3), dtype=np.uint8)
    img[:, :, 0] = (y_grad // 2 + x_grad // 2).astype(np.uint8)
    img[:, :, 1] = ((255 - y_grad) // 3 + x_grad // 2).astype(np.uint8)
    img[:, :, 2] = (y_grad // 2 + 45).astype(np.uint8)

    pil_img = Image.fromarray(img, mode="RGB")
    draw = ImageDraw.Draw(pil_img)
    for x in range(40, width - 40, 64):
        draw.line([(x, height // 6), (x, (5 * height) // 6)], fill=(235, 240, 245), width=3)
    for y in range(40, height - 40, 56):
        draw.line([(width // 8, y), ((7 * width) // 8, y)], fill=(25, 30, 40), width=3)
    draw.rectangle(
        [width // 4, height // 3, (3 * width) // 4, (2 * height) // 3],
        outline=(250, 210, 80),
        width=6,
    )

    buf = io.BytesIO()
    save_kwargs: dict[str, object] = {"format": "JPEG", "quality": 92}
    if exif is not None:
        save_kwargs["exif"] = exif
    pil_img.save(buf, **save_kwargs)
    return buf.getvalue()


def _make_blurry_jpeg(*, width: int = 640, height: int = 480) -> bytes:
    """Genera una imagen JPEG fuertemente desenfocada (Laplaciano < 100)."""
    base = _make_sharp_scene_jpeg(width=width, height=height)
    with Image.open(io.BytesIO(base)) as img:
        rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
    blurred = cv2.GaussianBlur(rgb, (45, 45), 14.0)
    buf = io.BytesIO()
    Image.fromarray(blurred, mode="RGB").save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _build_exif_with_datetime(dt_str: str) -> bytes:
    """Construye bloque EXIF real con DateTimeOriginal en UTC."""
    exif = Image.Exif()
    exif[271] = "VisioCam"
    exif[272] = "Inspector-Mobile"
    exif[306] = dt_str
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[36867] = dt_str
    exif_ifd[36868] = dt_str
    exif_ifd[36881] = "+00:00"
    return exif.tobytes()


async def _cleanup_test_tenant(session_factory, tenant_id: UUID) -> None:
    """Elimina de forma ordenada todas las filas pertenecientes al tenant de prueba."""
    async with session_factory() as session, session.begin():
        await session.execute(
            text("DELETE FROM fotos_siniestro WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM items_presupuesto_taller WHERE tenant_id = :tid"),
            {"tid": tenant_id},
        )
        await session.execute(
            text("DELETE FROM presupuestos_taller WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM siniestros WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM vehiculos WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM polizas WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM users WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


async def test_claims_crud_rbac_and_seeded_detail_read() -> None:
    """Valida POST /v1/claims, SLA Art. 56, GET /{id}, RBAC entre talleres y lectura seed."""
    base_settings = get_settings()
    engine = create_db_engine(base_settings)
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)

    tenant_id = uuid4()
    taller_1_id = uuid4()
    taller_2_id = uuid4()
    perito_id = uuid4()
    gerente_id = uuid4()
    poliza_vigente_id = uuid4()
    poliza_suspendida_id = uuid4()
    vehiculo_vigente_id = uuid4()
    vehiculo_suspendido_id = uuid4()

    suffix = tenant_id.hex[:8]
    pw = "ClaimsTest#2026"
    pw_hash = hash_password(pw)
    now = datetime.now(UTC)

    taller_1_email = f"taller1-{suffix}@visioperitaje.ar"
    taller_2_email = f"taller2-{suffix}@visioperitaje.ar"
    perito_email = f"perito-{suffix}@visioperitaje.ar"
    gerente_email = f"fraude-{suffix}@visioperitaje.ar"
    patente_vigente = f"AA{suffix[:3].upper()}ZZ"

    app = create_app(base_settings)

    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"claims-test-{suffix}",
                        nombre="Aseguradora Claims Test SA",
                        activo=True,
                    ),
                    User(
                        id=taller_1_id,
                        tenant_id=tenant_id,
                        email=taller_1_email,
                        password_hash=pw_hash,
                        nombre_completo="Taller Uno",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-1",
                        activo=True,
                    ),
                    User(
                        id=taller_2_id,
                        tenant_id=tenant_id,
                        email=taller_2_email,
                        password_hash=pw_hash,
                        nombre_completo="Taller Dos",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-2",
                        activo=True,
                    ),
                    User(
                        id=perito_id,
                        tenant_id=tenant_id,
                        email=perito_email,
                        password_hash=pw_hash,
                        nombre_completo="Perito Test",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    User(
                        id=gerente_id,
                        tenant_id=tenant_id,
                        email=gerente_email,
                        password_hash=pw_hash,
                        nombre_completo="Gerente Fraude Test",
                        rol=UserRole.GERENTE_ANTIFRAUDE,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_vigente_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-VIG-{suffix}",
                        asegurado_nombre="Asegurado Vigente",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("18000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("150000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Poliza(
                        id=poliza_suspendida_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-SUSP-{suffix}",
                        asegurado_nombre="Asegurado Suspendido",
                        estado=PolizaEstado.SUSPENDIDA,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("12000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Vehiculo(
                        id=vehiculo_vigente_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_vigente_id,
                        vin=f"8AD2C5F2900{suffix[:6].upper()}",
                        patente=patente_vigente,
                        marca="Peugeot",
                        modelo="208",
                        version="Feline",
                        anio=2023,
                    ),
                    Vehiculo(
                        id=vehiculo_suspendido_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_suspendida_id,
                        vin=f"8AP359A2900{suffix[:6].upper()}",
                        patente=f"BB{suffix[:3].upper()}YY",
                        marca="Fiat",
                        modelo="Cronos",
                        version="Precision",
                        anio=2022,
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Sin token -> 401
                assert (
                    await client.post(
                        "/v1/claims",
                        json={
                            "vehiculo_id": str(vehiculo_vigente_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Impacto frontal en esquina urbana.",
                        },
                    )
                ).status_code == 401

                t1_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_1_email, "password": pw}
                    )
                ).json()["access_token"]
                t2_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_2_email, "password": pw}
                    )
                ).json()["access_token"]
                perito_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": perito_email, "password": pw}
                    )
                ).json()["access_token"]
                gerente_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": gerente_email, "password": pw}
                    )
                ).json()["access_token"]

                # GERENTE_ANTIFRAUDE puede crear siniestros -> 201
                gerente_create = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {gerente_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_vigente_id),
                        "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": "Carga directa por gerencia antifraude.",
                    },
                )
                assert gerente_create.status_code == 201
                assert gerente_create.json()["estado"] == SiniestroEstado.BORRADOR.value

                # Póliza suspendida -> 422
                susp_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_suspendido_id),
                        "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": "Choque lateral en estacionamiento.",
                    },
                )
                assert susp_res.status_code == 422

                # Alta por vehiculo_id con presupuesto_taller y fecha_denuncia explícita
                fecha_oc = (now - timedelta(days=2)).replace(microsecond=0)
                fecha_den = (now - timedelta(days=1)).replace(microsecond=0)
                create_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_vigente_id),
                        "numero_siniestro": f"#TEST-{suffix}-1",
                        "fecha_ocurrencia": fecha_oc.isoformat(),
                        "fecha_denuncia": fecha_den.isoformat(),
                        "relato_denuncia": "Colisión leve en guardabarros delantero izquierdo.",
                        "ubicacion_lat": "-34.603722",
                        "ubicacion_lon": "-58.381592",
                        "reserva_economica_acid": "340000.00",
                        "presupuesto_taller": {
                            "taller_nombre": "Taller Uno S.R.L.",
                            "numero_presupuesto": f"PRES-{suffix}-1",
                            "items": [
                                {
                                    "codigo_pieza": PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                                    "descripcion_taller": "Reparación y pintura guardabarros",
                                    "accion_cotizada": TechnicalAction.REPARAR_Y_PINTAR.value,
                                    "horas_chapa_cotizadas": "4.00",
                                    "panos_pintura_cotizados": "1.00",
                                    "costo_repuesto_cotizado": "0.00",
                                    "costo_mano_obra_cotizado": "250000.00",
                                    "subtotal_item_cotizado": "250000.00",
                                }
                            ],
                        },
                    },
                )
                assert create_res.status_code == 201
                body_1 = create_res.json()
                claim_1_id = body_1["id"]
                assert body_1["estado"] == SiniestroEstado.BORRADOR.value
                assert body_1["numero_siniestro"] == f"#TEST-{suffix}-1"
                assert body_1["vehiculo"]["patente"] == patente_vigente
                assert body_1["poliza"]["numero_poliza"] == f"POL-VIG-{suffix}"
                assert len(body_1["presupuestos"]) == 1
                assert Decimal(body_1["presupuestos"][0]["total_presupuestado"]) == Decimal(
                    "250000.00"
                )
                sla_dt = datetime.fromisoformat(body_1["sla_vencimiento_art56"])
                den_dt = datetime.fromisoformat(body_1["fecha_denuncia"])
                assert sla_dt - den_dt == timedelta(days=30)

                # Número de siniestro duplicado -> 409
                dup_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_vigente_id),
                        "numero_siniestro": f"#TEST-{suffix}-1",
                        "fecha_ocurrencia": fecha_oc.isoformat(),
                        "relato_denuncia": "Reintento con número repetido.",
                    },
                )
                assert dup_res.status_code == 409

                # Alta por patente normalizada (minúsculas + espacios) por Perito
                create_patente = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {perito_token}"},
                    json={
                        "patente": f"  {patente_vigente.lower()}  ",
                        "fecha_ocurrencia": fecha_oc.isoformat(),
                        "relato_denuncia": "Roce en paragolpes delantero al estacionar.",
                    },
                )
                assert create_patente.status_code == 201
                assert create_patente.json()["numero_siniestro"].startswith(f"#{now.year}-")

                # Aislamiento RBAC: Taller 2 no puede leer el siniestro de Taller 1 (403)
                other_taller_get = await client.get(
                    f"/v1/claims/{claim_1_id}",
                    headers={"Authorization": f"Bearer {t2_token}"},
                )
                assert other_taller_get.status_code == 403

                # Perito y Taller 1 sí pueden leer detalle; ID inexistente -> 404
                perito_get = await client.get(
                    f"/v1/claims/{claim_1_id}",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert perito_get.status_code == 200
                assert perito_get.json()["id"] == claim_1_id

                assert (
                    await client.get(
                        f"/v1/claims/{uuid4()}",
                        headers={"Authorization": f"Bearer {perito_token}"},
                    )
                ).status_code == 404

                # Lectura read-only del caso demo #2026-088412 del tenant seeded
                demo_perito_token = (
                    await client.post(
                        "/v1/auth/login",
                        json={"email": "perito@visioperitaje.ar", "password": "Perito2026!"},
                    )
                ).json()["access_token"]
                seeded_detail = await client.get(
                    f"/v1/claims/{CASE_1_ID}",
                    headers={"Authorization": f"Bearer {demo_perito_token}"},
                )
                assert seeded_detail.status_code == 200
                seeded_json = seeded_detail.json()
                assert seeded_json["numero_siniestro"] == "#2026-088412"
                assert seeded_json["liquidacion_oficial"]["monto_a_indemnizar_neto"] == "220000.00"
                assert len(seeded_json["dictamenes_ia"]) == 1
                assert len(seeded_json["dictamenes_ia"][0]["detecciones"]) == 2
    finally:
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_upload_pack_blurry_422_valid_202_exif_atomicity_and_image_access(
    tmp_path: Path,
) -> None:
    """Valida upload-pack: rechazo 422 <50ms, 202 + Redis, atomicidad, EXIF EXC-02 e image."""
    base_settings = get_settings()
    local_storage_dir = tmp_path / "storage"
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(local_storage_dir),
        }
    )

    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)

    tenant_id = uuid4()
    taller_id = uuid4()
    other_taller_id = uuid4()
    perito_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()

    suffix = tenant_id.hex[:8]
    pw = "UploadPack#2026"
    pw_hash = hash_password(pw)
    now = datetime.now(UTC)

    taller_email = f"taller-up-{suffix}@visioperitaje.ar"
    other_taller_email = f"otro-up-{suffix}@visioperitaje.ar"
    perito_email = f"perito-up-{suffix}@visioperitaje.ar"

    app = create_app(test_settings)
    created_job_ids: list[str] = []

    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"upload-test-{suffix}",
                        nombre="Aseguradora Upload Test SA",
                        activo=True,
                    ),
                    User(
                        id=taller_id,
                        tenant_id=tenant_id,
                        email=taller_email,
                        password_hash=pw_hash,
                        nombre_completo="Taller Upload",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-UP",
                        activo=True,
                    ),
                    User(
                        id=other_taller_id,
                        tenant_id=tenant_id,
                        email=other_taller_email,
                        password_hash=pw_hash,
                        nombre_completo="Taller Ajeno",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-OT",
                        activo=True,
                    ),
                    User(
                        id=perito_id,
                        tenant_id=tenant_id,
                        email=perito_email,
                        password_hash=pw_hash,
                        nombre_completo="Perito Upload",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-UP-{suffix}",
                        asegurado_nombre="Asegurado Upload",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("15000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("120000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8AD2C5F2911{suffix[:6].upper()}",
                        patente=f"CC{suffix[:3].upper()}XX",
                        marca="Peugeot",
                        modelo="208",
                        anio=2023,
                    ),
                ]
            )

        sharp_bytes = _make_sharp_scene_jpeg(width=1280, height=720)
        blurry_bytes = _make_blurry_jpeg(width=640, height=480)
        future_dt = (now + timedelta(days=5)).strftime("%Y:%m:%d %H:%M:%S")
        future_exif = _build_exif_with_datetime(future_dt)
        exif_alert_bytes = _make_sharp_scene_jpeg(width=1024, height=768, exif=future_exif)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                taller_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_email, "password": pw}
                    )
                ).json()["access_token"]
                other_taller_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": other_taller_email, "password": pw}
                    )
                ).json()["access_token"]
                perito_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": perito_email, "password": pw}
                    )
                ).json()["access_token"]

                # Crear siniestro y precalentar conexiones DB/Forensics
                create_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {taller_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_id),
                        "fecha_ocurrencia": (now - timedelta(days=2)).isoformat(),
                        "fecha_denuncia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": "Impacto en frente y guardabarros izquierdo.",
                    },
                )
                assert create_res.status_code == 201
                claim_id = create_res.json()["id"]

                # Warmup real del endpoint upload-pack y threadpool forense antes de medir latencia
                warmup = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {taller_token}"},
                    files=[("files", ("warmup.jpg", blurry_bytes, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert warmup.status_code == 422

                # 1. Foto borrosa -> HTTP 422 en < 50 ms (3 muestras), 0 escrituras en storage/DB
                samples_ms: list[float] = []
                for _ in range(3):
                    t0 = time.perf_counter()
                    blur_res = await client.post(
                        f"/v1/claims/{claim_id}/evidence/upload-pack",
                        headers={"Authorization": f"Bearer {taller_token}"},
                        files=[("files", ("foto_movida.jpg", blurry_bytes, "image/jpeg"))],
                        data={"angulos": AnguloFoto.FRONTAL.value},
                    )
                    samples_ms.append((time.perf_counter() - t0) * 1000.0)
                    assert blur_res.status_code == 422
                    blur_err = blur_res.json()["error"]
                    assert blur_err["code"] == "EXC_01_OPTICAL_QUALITY"
                    assert blur_err["details"]["exception_code"] == "EXC-01"
                    assert blur_err["details"]["file_index"] == 0
                    assert blur_err["details"]["filename"] == "foto_movida.jpg"
                min_ms = min(samples_ms)
                max_ms = max(samples_ms)
                assert min_ms < 50.0, f"Rechazo 422 demoró mínimo {min_ms:.2f} ms (> 50 ms)"
                assert max_ms < 500.0, f"Rechazo 422 demoró máximo {max_ms:.2f} ms (> 500 ms)"
                assert not (local_storage_dir / "evidence-raw").exists()

                # 2. Lote mixto (nítida + borrosa) -> atomicidad 422 sin persistir foto 1
                mixed_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {taller_token}"},
                    files=[
                        ("files", ("nitida.jpg", sharp_bytes, "image/jpeg")),
                        ("files", ("borrosa.jpg", blurry_bytes, "image/jpeg")),
                    ],
                    data={"angulos": ["FRONTAL", "DETALLE_DANO"]},
                )
                assert mixed_res.status_code == 422
                assert mixed_res.json()["error"]["details"]["file_index"] == 1
                assert not (local_storage_dir / "evidence-raw").exists()

                # 3. Archivo no imagen -> HTTP 422 UNSUPPORTED_IMAGE_FORMAT
                bad_mime_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {taller_token}"},
                    files=[("files", ("nota.txt", b"esto no es una imagen", "text/plain"))],
                )
                assert bad_mime_res.status_code == 422
                assert bad_mime_res.json()["error"]["code"] == "UNSUPPORTED_IMAGE_FORMAT"

                # Confirmar 0 fotos en BD y estado sigue en BORRADOR
                detail_before = await client.get(
                    f"/v1/claims/{claim_id}",
                    headers={"Authorization": f"Bearer {taller_token}"},
                )
                assert detail_before.status_code == 200
                assert detail_before.json()["estado"] == SiniestroEstado.BORRADOR.value
                assert detail_before.json()["fotos"] == []

                # 4. Otro taller no puede subir evidencia al siniestro -> 403
                other_up = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {other_taller_token}"},
                    files=[("files", ("nitida.jpg", sharp_bytes, "image/jpeg"))],
                )
                assert other_up.status_code == 403

                # 5. Subida válida (2 fotos: una limpia + una con EXIF futuro EXC-02) -> HTTP 202
                ok_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {taller_token}"},
                    files=[
                        ("files", ("frontal.jpg", sharp_bytes, "image/jpeg")),
                        ("files", ("detalle_exif.jpg", exif_alert_bytes, "image/jpeg")),
                    ],
                    data={"angulos": "FRONTAL,DETALLE_DANO"},
                )
                assert ok_res.status_code == 202
                ok_body = ok_res.json()
                assert ok_body["claim_id"] == claim_id
                assert ok_body["estado_siniestro"] == SiniestroEstado.EVIDENCIA_CARGADA.value
                assert ok_body["queue_status"] == "QUEUED"
                assert ok_body["uploaded_count"] == 2
                assert ok_body["alerta_exif_detectada"] is True
                created_job_ids.append(ok_body["job_id"])

                # Verificar job registrado en Redis
                redis_client = app.state.redis_client
                job_raw = await redis_client.get(f"job:{ok_body['job_id']}")
                assert job_raw is not None
                job_data = json.loads(job_raw)
                assert job_data["status"] == "QUEUED"
                assert job_data["claim_id"] == claim_id

                foto_1 = ok_body["fotos"][0]
                foto_2 = ok_body["fotos"][1]
                assert foto_1["angulo"] == AnguloFoto.FRONTAL.value
                assert foto_1["sha256_raw"] == hashlib.sha256(sharp_bytes).hexdigest()
                assert Decimal(foto_1["varianza_laplaciano"]) > Decimal("100")
                assert foto_2["alerta_exif"] is True

                # Verificar detalle persistido en BD
                detail_after = await client.get(
                    f"/v1/claims/{claim_id}",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert detail_after.status_code == 200
                detail_json = detail_after.json()
                assert detail_json["estado"] == SiniestroEstado.EVIDENCIA_CARGADA.value
                assert detail_json["flag_alerta_exif"] is True
                assert len(detail_json["fotos"]) == 2

                # 6. Recuperar evidencia WebP 1024x1024 (taller y perito) y RAW (solo perito/fraude)
                img_webp_res = await client.get(
                    foto_1["image_url"],
                    headers={"Authorization": f"Bearer {taller_token}"},
                )
                assert img_webp_res.status_code == 200
                assert img_webp_res.headers["content-type"] == "image/webp"
                assert img_webp_res.headers.get("X-Evidence-SHA256") == hashlib.sha256(
                    img_webp_res.content
                ).hexdigest()
                with Image.open(io.BytesIO(img_webp_res.content)) as webp_img:
                    assert webp_img.format == "WEBP"
                    assert webp_img.size == (1024, 1024)

                raw_forbidden = await client.get(
                    f"{foto_1['image_url']}?variant=raw",
                    headers={"Authorization": f"Bearer {taller_token}"},
                )
                assert raw_forbidden.status_code == 403

                raw_perito = await client.get(
                    f"{foto_1['image_url']}?variant=raw",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert raw_perito.status_code == 200
                assert raw_perito.content == sharp_bytes
                assert raw_perito.headers.get("X-Evidence-SHA256") == hashlib.sha256(
                    sharp_bytes
                ).hexdigest()
    finally:
        # Limpiar claves de test en Redis si existieran
        if created_job_ids and getattr(app.state, "redis_client", None) is not None:
            for jid in created_job_ids:
                await app.state.redis_client.delete(f"job:{jid}")
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_upload_pack_rejects_oversize_payload_with_413(tmp_path: Path) -> None:
    """Valida rechazo HTTP 413 PAYLOAD_TOO_LARGE cuando un archivo supera el límite MB."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_413"),
            "max_upload_size_mb": 1,
        }
    )

    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    taller_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "Oversize#2026"
    taller_email = f"taller-413-{suffix}@visioperitaje.ar"
    now = datetime.now(UTC)

    app = create_app(test_settings)
    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"oversize-{suffix}",
                        nombre="Tenant Oversize",
                        activo=True,
                    ),
                    User(
                        id=taller_id,
                        tenant_id=tenant_id,
                        email=taller_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller 413",
                        rol=UserRole.TALLER,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-413-{suffix}",
                        asegurado_nombre="Asegurado 413",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("10000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=10),
                        vigencia_hasta=now + timedelta(days=355),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8AD2C5F2922{suffix[:6].upper()}",
                        patente=f"DD{suffix[:3].upper()}WW",
                        marca="Peugeot",
                        modelo="208",
                        anio=2023,
                    ),
                ]
            )

        oversize_payload = b"\xff\xd8\xff\xe0" + (b"\x00" * 1_150_000)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_email, "password": pw}
                    )
                ).json()["access_token"]
                claim_id = (
                    await client.post(
                        "/v1/claims",
                        headers={"Authorization": f"Bearer {token}"},
                        json={
                            "vehiculo_id": str(vehiculo_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Prueba de límite máximo de archivo.",
                        },
                    )
                ).json()["id"]

                res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("pesada.jpg", oversize_payload, "image/jpeg"))],
                )
                assert res.status_code == 413
                assert res.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    finally:
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_upload_pack_live_minio_integration_when_s3_enabled() -> None:
    """Valida upload-pack y recuperación de imagen contra MinIO real cuando STORAGE_BACKEND=s3."""
    settings = get_settings()
    if settings.storage_backend.strip().lower() not in {"s3", "minio", "supabase"}:
        return

    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    perito_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "MinioPack#2026"
    perito_email = f"perito-minio-{suffix}@visioperitaje.ar"
    now = datetime.now(UTC)

    app = create_app(settings)
    raw_keys_to_clean: list[str] = []
    webp_keys_to_clean: list[str] = []
    job_ids_to_clean: list[str] = []

    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"minio-up-{suffix}",
                        nombre="Tenant MinIO Upload",
                        activo=True,
                    ),
                    User(
                        id=perito_id,
                        tenant_id=tenant_id,
                        email=perito_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Perito MinIO",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-S3-{suffix}",
                        asegurado_nombre="Asegurado MinIO",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("15000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("120000.00"),
                        vigencia_desde=now - timedelta(days=15),
                        vigencia_hasta=now + timedelta(days=350),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8AD2C5F2933{suffix[:6].upper()}",
                        patente=f"EE{suffix[:3].upper()}VV",
                        marca="Peugeot",
                        modelo="208",
                        anio=2023,
                    ),
                ]
            )

        sharp_bytes = _make_sharp_scene_jpeg(width=1024, height=768)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                token = (
                    await client.post(
                        "/v1/auth/login", json={"email": perito_email, "password": pw}
                    )
                ).json()["access_token"]
                claim_id = (
                    await client.post(
                        "/v1/claims",
                        headers={"Authorization": f"Bearer {token}"},
                        json={
                            "vehiculo_id": str(vehiculo_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Prueba live MinIO upload-pack.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("minio.jpg", sharp_bytes, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                up_body = up_res.json()
                job_ids_to_clean.append(up_body["job_id"])
                foto_url = up_body["fotos"][0]["image_url"]
                foto_id = UUID(up_body["fotos"][0]["id"])

                async with session_factory() as check_session:
                    foto_row = (
                        await check_session.execute(
                            select(FotoSiniestro).where(FotoSiniestro.id == foto_id)
                        )
                    ).scalar_one()
                    raw_keys_to_clean.append(foto_row.s3_key_raw)
                    webp_keys_to_clean.append(foto_row.s3_key_webp_1024)

                img_res = await client.get(
                    foto_url,
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert img_res.status_code == 200
                assert img_res.headers["content-type"] == "image/webp"

                raw_res = await client.get(
                    f"{foto_url}?variant=raw",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert raw_res.status_code == 200
                assert raw_res.content == sharp_bytes
    finally:
        storage = getattr(app.state, "storage_adapter", None)
        if storage is not None:
            for wk in webp_keys_to_clean:
                await storage.delete_webp(wk)
            for rk in raw_keys_to_clean:
                await storage._delete_object(storage.bucket_raw, rk)
        if getattr(app.state, "redis_client", None) is not None:
            for jid in job_ids_to_clean:
                await app.state.redis_client.delete(f"job:{jid}")
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_openapi_exposes_claims_and_upload_pack_endpoints() -> None:
    """Verifica que /openapi.json documente los endpoints CRUD e ingesta de siniestros."""
    app = create_app(get_settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/openapi.json")

    assert res.status_code == 200
    paths = res.json()["paths"]
    assert "get" in paths["/v1/claims"]
    assert "post" in paths["/v1/claims"]
    assert "get" in paths["/v1/claims/{claim_id}"]
    assert "post" in paths["/v1/claims/{claim_id}/evidence/upload-pack"]
    assert "get" in paths["/v1/claims/{claim_id}/evidence/{foto_id}/image"]

    # Confirmar que el conteo del seed sigue intacto (no contaminado)
    engine = create_db_engine(get_settings())
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as s:
            count_fotos = (
                await s.execute(select(func.count()).select_from(FotoSiniestro))
            ).scalar_one()
            assert count_fotos >= 4
    finally:
        await engine.dispose()


async def test_taller_rbac_analyze_forbidden_and_neutral_antifraud_masking() -> None:
    """Valida bloqueo IA para TALLER y vista neutra sin exponer fraude ni baremo previo."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "TallerMask#2026"
    now = datetime.now(UTC)

    taller_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    claim_fraud_id = uuid4()
    claim_approved_id = uuid4()
    twin_id = uuid4()
    taller_email = f"taller-mask-{suffix}@redhomologada.ar"

    app = create_app(settings)

    try:
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_id)
            session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"mask-{suffix}",
                        nombre="Aseguradora Mask SA",
                        activo=True,
                    ),
                    User(
                        id=taller_id,
                        tenant_id=tenant_id,
                        email=taller_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller Mask",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-M1",
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-MK-{suffix}",
                        asegurado_nombre="Asegurado Mask",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("20000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8ADMK{suffix.upper()}1234",
                        patente=f"MK{suffix[:3].upper()}01",
                        marca="Volkswagen",
                        modelo="Polo",
                        anio=2024,
                    ),
                    Siniestro(
                        id=twin_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_id,
                        creado_por_user_id=None,
                        numero_siniestro=f"#TWIN-{suffix}",
                        estado=SiniestroEstado.LIQUIDADO_OFICIAL.value,
                        fecha_ocurrencia=now - timedelta(days=60),
                        fecha_denuncia=now - timedelta(days=59),
                        sla_vencimiento_art56=now - timedelta(days=29),
                        relato_denuncia="Siniestro previo histórico.",
                    ),
                    Siniestro(
                        id=claim_fraud_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_id,
                        creado_por_user_id=taller_id,
                        numero_siniestro=f"#FRD-{suffix}",
                        estado=SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value,
                        fecha_ocurrencia=now - timedelta(days=3),
                        fecha_denuncia=now - timedelta(days=2),
                        sla_vencimiento_art56=now + timedelta(days=28),
                        relato_denuncia="Siniestro en revisión antifraude.",
                        reserva_economica_acid=Decimal("450000.00"),
                        flag_sospecha_fraude=True,
                        flag_alerta_exif=True,
                        twin_claim_id=twin_id,
                    ),
                    Siniestro(
                        id=claim_approved_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_id,
                        creado_por_user_id=taller_id,
                        numero_siniestro=f"#APR-{suffix}",
                        estado=SiniestroEstado.LIQUIDADO_OFICIAL.value,
                        fecha_ocurrencia=now - timedelta(days=5),
                        fecha_denuncia=now - timedelta(days=4),
                        sla_vencimiento_art56=now + timedelta(days=26),
                        relato_denuncia="Siniestro aprobado oficialmente.",
                        reserva_economica_acid=Decimal("250000.00"),
                    ),
                ]
            )
            await session.flush()

            session.add(
                FotoSiniestro(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    siniestro_id=claim_fraud_id,
                    angulo=AnguloFoto.FRONTAL.value,
                    s3_key_raw=f"{tenant_id}/{claim_fraud_id}/raw.jpg",
                    s3_key_webp_1024=f"{tenant_id}/{claim_fraud_id}/web.webp",
                    mime_type="image/webp",
                    tamano_bytes_raw=1024,
                    tamano_bytes_webp=512,
                    sha256_raw="b" * 64,
                    server_timestamp_utc=now,
                    varianza_laplaciano=Decimal("210.0000"),
                    brillo_medio=Decimal("120.0000"),
                    validacion_forense_ok=True,
                    alerta_exif=True,
                    alerta_ela=True,
                )
            )
            session.add(
                DictamenPericialIA(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    siniestro_id=claim_fraud_id,
                    vlm_backend="mock",
                    vlm_model_tier=VlmModelTier.MOCK.value,
                    vlm_model_name="mock-v1",
                    latency_ms=10,
                    prompt_tokens=10,
                    completion_tokens=10,
                    total_tokens=20,
                    telemetry_estimated_cost_usd=Decimal("0.000100"),
                    max_cosine_similarity=Decimal("0.9500"),
                    duplicate_detected=True,
                    twin_claim_id=twin_id,
                )
            )
            session.add(
                LiquidacionOficial(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    siniestro_id=claim_fraud_id,
                    estado=LiquidacionEstado.BLOQUEADA_ANTIFRAUDE.value,
                    total_presupuesto_taller=Decimal("600000.00"),
                    total_baremo_cesvi=Decimal("450000.00"),
                    ahorro_sobreprecio_detectado=Decimal("150000.00"),
                    monto_franquicia_aplicada=Decimal("100000.00"),
                    monto_a_indemnizar_neto=Decimal("350000.00"),
                    suma_asegurada_referencia=Decimal("20000000.00"),
                    ratio_destruccion_total_pct=Decimal("2.25"),
                    es_destruccion_total=False,
                    bloqueada_por_fraude=True,
                    desglose_auditoria_json=[],
                )
            )
            session.add(
                LiquidacionOficial(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    siniestro_id=claim_approved_id,
                    estado=LiquidacionEstado.APROBADA_OFICIAL.value,
                    total_presupuesto_taller=Decimal("400000.00"),
                    total_baremo_cesvi=Decimal("350000.00"),
                    ahorro_sobreprecio_detectado=Decimal("50000.00"),
                    monto_franquicia_aplicada=Decimal("100000.00"),
                    monto_a_indemnizar_neto=Decimal("250000.00"),
                    suma_asegurada_referencia=Decimal("20000000.00"),
                    ratio_destruccion_total_pct=Decimal("1.75"),
                    es_destruccion_total=False,
                    bloqueada_por_fraude=False,
                    desglose_auditoria_json=[],
                )
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                token = (
                    await client.post(
                        "/v1/auth/login",
                        json={"email": taller_email, "password": pw},
                    )
                ).json()["access_token"]
                hdr = {"Authorization": f"Bearer {token}"}

                # 1. TALLER propietario NO puede disparar analyze-damage -> 403
                r_analyze = await client.post(
                    f"/v1/claims/{claim_fraud_id}/analyze-damage",
                    headers=hdr,
                )
                assert r_analyze.status_code == 403

                # 2. Filtro por BLOQUEADO_ANTIFRAUDE devuelve vacío para TALLER
                r_list_fraud = await client.get(
                    "/v1/claims?estado=BLOQUEADO_ANTIFRAUDE",
                    headers=hdr,
                )
                assert r_list_fraud.status_code == 200
                assert r_list_fraud.json()["total"] == 0

                # 3. Filtro PENDIENTE_AUDITORIA_HUMANA enmascara el bloqueo antifraude
                r_list_pending = await client.get(
                    "/v1/claims?estado=PENDIENTE_AUDITORIA_HUMANA",
                    headers=hdr,
                )
                assert r_list_pending.status_code == 200
                pending_items = r_list_pending.json()["items"]
                assert len(pending_items) == 1
                fraud_summary = pending_items[0]
                assert fraud_summary["id"] == str(claim_fraud_id)
                assert fraud_summary["estado"] == "PENDIENTE_AUDITORIA_HUMANA"
                assert fraud_summary["flag_sospecha_fraude"] is False
                assert fraud_summary["flag_alerta_exif"] is False
                assert fraud_summary["twin_claim_id"] is None
                assert fraud_summary["total_baremo_cesvi"] is None
                assert fraud_summary["monto_a_indemnizar_neto"] is None
                assert fraud_summary["reserva_economica_acid"] == "0.00"

                # 4. Detalle bloqueado oculta fraude, EXIF, dictamen y liquidación previa
                r_detail_fraud = await client.get(f"/v1/claims/{claim_fraud_id}", headers=hdr)
                assert r_detail_fraud.status_code == 200
                detail_fraud = r_detail_fraud.json()
                assert detail_fraud["estado"] == "PENDIENTE_AUDITORIA_HUMANA"
                assert detail_fraud["flag_sospecha_fraude"] is False
                assert detail_fraud["fraude_desestimado"] is False
                assert detail_fraud["flag_alerta_exif"] is False
                assert detail_fraud["twin_claim_id"] is None
                assert detail_fraud["dictamenes_ia"] == []
                assert detail_fraud["liquidacion_oficial"] is None
                assert detail_fraud["reserva_economica_acid"] == "0.00"
                assert detail_fraud["fotos"][0]["alerta_exif"] is False
                assert detail_fraud["fotos"][0]["alerta_ela"] is False

                # 5. Ampliación sobre expediente bloqueado responde 409 neutro
                r_supp = await client.post(
                    f"/v1/claims/{claim_fraud_id}/budgets",
                    headers=hdr,
                    json={
                        "taller_nombre": "Taller Mask",
                        "numero_presupuesto": "PRE-MASK-2",
                        "items": [
                            {
                                "codigo_pieza": PieceCode.PIEZA_CAPOT.value,
                                "descripcion_taller": "Reparación capot",
                                "accion_cotizada": TechnicalAction.REPARAR_Y_PINTAR.value,
                                "horas_chapa_cotizadas": "3.00",
                                "panos_pintura_cotizados": "1.00",
                                "costo_repuesto_cotizado": "0.00",
                                "costo_mano_obra_cotizado": "150000.00",
                                "subtotal_item_cotizado": "150000.00",
                            }
                        ],
                    },
                )
                assert r_supp.status_code == 409
                assert "BLOQUEADO_ANTIFRAUDE" not in r_supp.text

                # 6. Una vez LIQUIDADO_OFICIAL + APROBADA_OFICIAL, TALLER sí ve liquidación aprobada
                r_detail_ok = await client.get(f"/v1/claims/{claim_approved_id}", headers=hdr)
                assert r_detail_ok.status_code == 200
                detail_ok = r_detail_ok.json()
                assert detail_ok["estado"] == "LIQUIDADO_OFICIAL"
                assert detail_ok["liquidacion_oficial"] is not None
                assert detail_ok["liquidacion_oficial"]["monto_a_indemnizar_neto"] == "250000.00"
    finally:
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_workshops_endpoint_and_claim_workshop_attribution() -> None:
    """Valida GET /v1/claims/workshops y atribución de taller en listado/detalle."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    other_tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "WorkshopTest#2026"
    now = datetime.now(UTC)

    perito_email = f"perito-ws-{suffix}@visioperitaje.ar"
    taller_active_email = f"taller-ws-act-{suffix}@redhomologada.ar"
    taller_inactive_email = f"taller-ws-inact-{suffix}@redhomologada.ar"
    other_taller_email = f"taller-ws-other-{suffix}@redhomologada.ar"

    taller_active_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    app = create_app(settings)

    try:
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_id)
            session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"ws-{suffix}",
                        nombre="Aseguradora WS",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        email=perito_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Perito WS",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    User(
                        id=taller_active_id,
                        tenant_id=tenant_id,
                        email=taller_active_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller Homologado Sur",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-SUR-01",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        email=taller_inactive_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller Inactivo",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-OLD-99",
                        activo=False,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-WS-{suffix}",
                        asegurado_nombre="Asegurado WS",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("15000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=20),
                        vigencia_hasta=now + timedelta(days=345),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8ADWS{suffix.upper()}9999",
                        patente=f"WS{suffix[:3].upper()}01",
                        marca="Toyota",
                        modelo="Corolla",
                        anio=2024,
                    ),
                ]
            )

        async with session_factory() as other_sess, other_sess.begin():
            await set_tenant_context(other_sess, other_tenant_id)
            other_sess.add_all(
                [
                    Tenant(
                        id=other_tenant_id,
                        slug=f"ws-other-{suffix}",
                        nombre="Aseguradora WS B",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=other_tenant_id,
                        email=other_taller_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller Otro Tenant",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-EXT-01",
                        activo=True,
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                assert (await client.get("/v1/claims/workshops")).status_code == 401

                perito_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": perito_email, "password": pw}
                    )
                ).json()["access_token"]
                taller_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_active_email, "password": pw}
                    )
                ).json()["access_token"]

                ws_res = await client.get(
                    "/v1/claims/workshops",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert ws_res.status_code == 200
                ws_body = ws_res.json()
                assert ws_body["total"] == 1
                assert ws_body["items"][0]["id"] == str(taller_active_id)
                assert ws_body["items"][0]["nombre_completo"] == "Taller Homologado Sur"
                assert ws_body["items"][0]["taller_codigo"] == "TAL-SUR-01"
                assert "email" not in ws_body["items"][0]

                c_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {taller_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_id),
                        "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": "Daño en puerta delantera por roce de columna.",
                    },
                )
                assert c_res.status_code == 201
                c_body = c_res.json()
                assert c_body["creado_por_nombre"] == "Taller Homologado Sur"
                assert c_body["creado_por_rol"] == "TALLER"
                assert c_body["taller_codigo"] == "TAL-SUR-01"
                assert c_body["taller_origen_nombre"] == "Taller Homologado Sur"

                list_res = await client.get(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert list_res.status_code == 200
                item = list_res.json()["items"][0]
                assert item["creado_por_nombre"] == "Taller Homologado Sur"
                assert item["creado_por_rol"] == "TALLER"
                assert item["taller_codigo"] == "TAL-SUR-01"
                assert item["taller_origen_nombre"] == "Taller Homologado Sur"
    finally:
        await _cleanup_test_tenant(session_factory, tenant_id)
        await _cleanup_test_tenant(session_factory, other_tenant_id)
        await engine.dispose()
