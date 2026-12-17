"""Pruebas de casos borde para embeddings 768d y detección antifraude pgvector HNSW (EXC-03)."""

from __future__ import annotations

import hashlib
import io
import math
import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np
import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.models import (
    AnguloFoto,
    FotoSiniestro,
    FranquiciaTipo,
    Poliza,
    PolizaEstado,
    Siniestro,
    SiniestroEstado,
    Tenant,
    Vehiculo,
)
from app.services.embeddings import (
    EMBEDDING_DIMENSION,
    EmbeddingComputationError,
    EmbeddingConfigurationError,
    Perceptual768EmbeddingProvider,
    ScreeningTimeoutError,
    SigLipLocalEmbeddingProvider,
    compute_and_screen_claim_photos,
    create_embedding_provider,
    search_similar_claim_photos,
)
from app.services.storage import (
    LocalStorageAdapter,
    build_raw_object_key,
    build_webp_object_key,
)


def _encode_webp(rgb: np.ndarray, *, quality: int = 85) -> bytes:
    """Codifica un array RGB numpy en bytes WebP."""
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="WEBP", quality=quality)
    return buf.getvalue()


def _make_realistic_car_scene_rgb(width: int = 1024, height: int = 1024) -> np.ndarray:
    """Genera una escena sintética realista de vehículo frontal con patente y daño."""
    y_grad = np.linspace(135, 220, height, dtype=np.uint8)[:, None]
    x_grad = np.linspace(30, 80, width, dtype=np.uint8)[None, :]
    canvas = np.empty((height, width, 3), dtype=np.uint8)
    canvas[:, :, 0] = np.clip(y_grad - 20 + x_grad // 3, 0, 255).astype(np.uint8)
    canvas[:, :, 1] = np.clip(y_grad - 5 + x_grad // 4, 0, 255).astype(np.uint8)
    canvas[:, :, 2] = np.clip(y_grad + 15, 0, 255).astype(np.uint8)

    pil = Image.fromarray(canvas, mode="RGB")
    draw = ImageDraw.Draw(pil)

    # Pavimento / taller en la mitad inferior
    horizon_y = int(height * 0.52)
    draw.rectangle([0, horizon_y, width, height], fill=(78, 82, 88))
    for stripe_x in range(40, width, 160):
        draw.polygon(
            [
                (stripe_x, height),
                (stripe_x + 30, height),
                (stripe_x + 70, horizon_y + 40),
                (stripe_x + 55, horizon_y + 40),
            ],
            fill=(108, 112, 118),
        )

    # Silueta del capot y carrocería azul acero
    draw.polygon(
        [
            (int(width * 0.18), int(height * 0.42)),
            (int(width * 0.82), int(height * 0.42)),
            (int(width * 0.88), int(height * 0.62)),
            (int(width * 0.12), int(height * 0.62)),
        ],
        fill=(44, 86, 138),
        outline=(25, 45, 78),
    )
    # Parabrisas
    draw.polygon(
        [
            (int(width * 0.25), int(height * 0.24)),
            (int(width * 0.75), int(height * 0.24)),
            (int(width * 0.80), int(height * 0.42)),
            (int(width * 0.20), int(height * 0.42)),
        ],
        fill=(145, 178, 205),
        outline=(30, 40, 55),
    )
    # Paragolpes delantero y parrilla
    draw.rounded_rectangle(
        [int(width * 0.14), int(height * 0.60), int(width * 0.86), int(height * 0.78)],
        radius=24,
        fill=(55, 62, 72),
        outline=(22, 26, 32),
        width=4,
    )
    draw.rectangle(
        [int(width * 0.34), int(height * 0.61), int(width * 0.66), int(height * 0.70)],
        fill=(24, 26, 30),
        outline=(180, 185, 192),
        width=3,
    )
    for gy in range(int(height * 0.63), int(height * 0.69), 14):
        draw.line(
            [(int(width * 0.35), gy), (int(width * 0.65), gy)],
            fill=(120, 126, 134),
            width=2,
        )

    # Ópticas delanteras izquierda y derecha
    draw.polygon(
        [
            (int(width * 0.16), int(height * 0.51)),
            (int(width * 0.31), int(height * 0.54)),
            (int(width * 0.30), int(height * 0.60)),
            (int(width * 0.15), int(height * 0.58)),
        ],
        fill=(238, 244, 250),
        outline=(40, 48, 60),
    )
    draw.polygon(
        [
            (int(width * 0.69), int(height * 0.54)),
            (int(width * 0.84), int(height * 0.51)),
            (int(width * 0.85), int(height * 0.58)),
            (int(width * 0.70), int(height * 0.60)),
        ],
        fill=(238, 244, 250),
        outline=(40, 48, 60),
    )

    # Patente mercosur con caracteres simulados
    plate_box = [int(width * 0.40), int(height * 0.71), int(width * 0.60), int(height * 0.76)]
    draw.rectangle(plate_box, fill=(242, 244, 246), outline=(25, 30, 40), width=3)
    band_h = max(3, int(round((plate_box[3] - plate_box[1]) * 0.24)))
    draw.rectangle(
        [plate_box[0], plate_box[1], plate_box[2], plate_box[1] + band_h],
        fill=(22, 72, 168),
    )
    char_step = max(6, (plate_box[2] - plate_box[0]) // 8)
    char_w = max(3, char_step // 2)
    y_top = plate_box[1] + band_h + max(2, band_h // 2)
    y_bot = max(y_top + 2, plate_box[3] - max(2, band_h // 2))
    for idx, px in enumerate(range(plate_box[0] + char_w, plate_box[2] - char_w, char_step)):
        draw.rectangle([px, y_top, min(px + char_w, plate_box[2] - 2), y_bot], fill=(20, 22, 26))
        if idx % 2 == 0:
            draw.line(
                [(px, y_top), (min(px + char_w, plate_box[2] - 2), y_bot)],
                fill=(235, 238, 242),
                width=max(1, width // 340),
            )

    # Abolladura y raspón en guardabarros / paragolpes izquierdo
    draw.ellipse(
        [int(width * 0.18), int(height * 0.62), int(width * 0.32), int(height * 0.74)],
        fill=(182, 72, 54),
        outline=(240, 198, 92),
        width=4,
    )
    for offset in range(-18, 24, 9):
        draw.line(
            [
                (int(width * 0.19), int(height * 0.67) + offset),
                (int(width * 0.31), int(height * 0.65) + offset),
            ],
            fill=(245, 240, 230),
            width=2,
        )

    return np.array(pil, dtype=np.uint8, copy=True)


def _crop_5_percent_and_brighten(rgb: np.ndarray) -> np.ndarray:
    """Recorta un 5% por cada borde y altera brillo (+30 y factor 1.2) manteniendo 1024x1024."""
    h, w = rgb.shape[:2]
    margin_y = max(1, int(round(h * 0.05)))
    margin_x = max(1, int(round(w * 0.05)))
    cropped = rgb[margin_y : h - margin_y, margin_x : w - margin_x]

    bright = np.clip(cropped.astype(np.float32) * 1.2 + 30.0, 0.0, 255.0).astype(np.uint8)
    resized = Image.fromarray(bright, mode="RGB").resize((w, h), Image.Resampling.LANCZOS)
    return np.array(resized, dtype=np.uint8, copy=True)


def _make_distinct_scene_rgb(width: int = 1024, height: int = 1024) -> np.ndarray:
    """Genera una escena completamente distinta (interior/trasera verde-carmín con grilla)."""
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    y_idx = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    x_idx = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    canvas[:, :, 0] = np.clip(165.0 * (1.0 - y_idx) + 35.0 * x_idx, 0, 255).astype(np.uint8)
    canvas[:, :, 1] = np.clip(35.0 + 130.0 * x_idx, 0, 255).astype(np.uint8)
    canvas[:, :, 2] = np.clip(40.0 + 95.0 * y_idx, 0, 255).astype(np.uint8)

    pil = Image.fromarray(canvas, mode="RGB")
    draw = ImageDraw.Draw(pil)

    # Patrón geométrico diagonal y bloques circulares opuestos a la escena frontal
    for step in range(-height, width, 96):
        draw.line([(step, 0), (step + height, height)], fill=(245, 225, 90), width=8)
    for cx, cy, rad in (
        (220, 260, 110),
        (780, 240, 95),
        (512, 760, 150),
    ):
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(32, 145, 88), width=6)
        draw.ellipse(
            [cx - rad // 2, cy - rad // 2, cx + rad // 2, cy + rad // 2],
            fill=(210, 42, 68),
        )
    return np.array(pil, dtype=np.uint8, copy=True)


async def _cleanup_tenants_and_role(
    session_factory,
    tenant_ids: list[UUID],
    *,
    role_name: str | None = None,
) -> None:
    """Elimina en orden seguro todas las filas de los tenants y el rol RLS temporal."""
    async with session_factory() as session, session.begin():
        for tid in tenant_ids:
            await session.execute(
                text("DELETE FROM fotos_siniestro WHERE tenant_id = :tid"), {"tid": tid}
            )
            await session.execute(
                text("DELETE FROM siniestros WHERE tenant_id = :tid"), {"tid": tid}
            )
            await session.execute(
                text("DELETE FROM vehiculos WHERE tenant_id = :tid"), {"tid": tid}
            )
            await session.execute(
                text("DELETE FROM polizas WHERE tenant_id = :tid"), {"tid": tid}
            )
            await session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tid})

        if role_name:
            await session.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role_name}') THEN
                            REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {role_name};
                            REVOKE USAGE ON SCHEMA public FROM {role_name};
                            DROP ROLE {role_name};
                        END IF;
                    END
                    $$;
                    """
                )
            )


async def _persist_claim_photo(
    session,
    *,
    storage: LocalStorageAdapter,
    tenant_id: UUID,
    claim_id: UUID,
    webp_bytes: bytes,
    embedding: list[float] | None,
    angulo: AnguloFoto = AnguloFoto.FRONTAL,
) -> FotoSiniestro:
    """Guarda evidencia WebP en LocalStorageAdapter y crea el registro FotoSiniestro."""
    foto_id = uuid4()
    sha_hex = hashlib.sha256(webp_bytes).hexdigest()
    now = datetime.now(UTC)

    raw_obj = await storage.put_raw(
        build_raw_object_key(tenant_id, claim_id, sha_hex, "webp"),
        webp_bytes,
        content_type="image/webp",
        server_timestamp_utc=now,
    )
    webp_obj = await storage.put_webp(
        build_webp_object_key(tenant_id, claim_id, foto_id),
        webp_bytes,
        content_type="image/webp",
        server_timestamp_utc=now,
    )

    foto = FotoSiniestro(
        id=foto_id,
        tenant_id=tenant_id,
        siniestro_id=claim_id,
        angulo=angulo.value,
        s3_key_raw=raw_obj.storage_key,
        s3_key_webp_1024=webp_obj.storage_key,
        mime_type="image/webp",
        tamano_bytes_raw=len(webp_bytes),
        tamano_bytes_webp=len(webp_bytes),
        sha256_raw=sha_hex,
        server_timestamp_utc=now,
        varianza_laplaciano=Decimal("450.0000"),
        brillo_medio=Decimal("128.0000"),
        ela_score=Decimal("4.5000"),
        validacion_forense_ok=True,
        alerta_exif=False,
        alerta_ela=False,
        embedding_siglip_768=embedding,
    )
    session.add(foto)
    return foto


def test_perceptual_768_vector_properties_determinism_flat_and_corrupt() -> None:
    """Valida dimensión 768, finitud, norma L2=1, determinismo, imagen plana y bytes corruptos."""
    provider = Perceptual768EmbeddingProvider()
    assert provider.provider_name == "perceptual_768"

    scene_webp = _encode_webp(_make_realistic_car_scene_rgb())
    vec_1 = provider.compute_embedding(scene_webp)
    vec_2 = provider.compute_embedding(scene_webp)

    assert len(vec_1) == EMBEDDING_DIMENSION == 768
    assert all(isinstance(val, float) and math.isfinite(val) for val in vec_1)
    assert math.isclose(float(np.linalg.norm(vec_1)), 1.0, abs_tol=1e-5)
    assert vec_1 == vec_2

    # Imagen plana (color uniforme): sin NaN/Inf, dimensión 768 y norma unitaria
    flat_rgb = np.full((256, 256, 3), 128, dtype=np.uint8)
    flat_webp = _encode_webp(flat_rgb)
    flat_vec = provider.compute_embedding(flat_webp)

    assert len(flat_vec) == EMBEDDING_DIMENSION == 768
    assert all(math.isfinite(val) for val in flat_vec)
    assert math.isclose(float(np.linalg.norm(flat_vec)), 1.0, abs_tol=1e-5)

    # Bytes corruptos o vacíos -> EmbeddingComputationError
    with pytest.raises(EmbeddingComputationError):
        provider.compute_embedding(b"not-a-valid-image-payload")
    with pytest.raises(EmbeddingComputationError):
        provider.compute_embedding(b"")


def test_create_embedding_provider_switching_and_siglip_missing_deps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valida conmutación de proveedor, siglip_local sin dependencias y error por inválido."""
    default_provider = create_embedding_provider(Settings(embedding_provider="perceptual_768"))
    assert isinstance(default_provider, Perceptual768EmbeddingProvider)
    assert default_provider.provider_name == "perceptual_768"

    siglip_provider = create_embedding_provider(Settings(embedding_provider="siglip_local"))
    assert isinstance(siglip_provider, SigLipLocalEmbeddingProvider)
    assert siglip_provider.provider_name == "siglip_local"

    # Garantizar fallo determinístico por dependencias opcionales ausentes
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "transformers", None)
    sample_webp = _encode_webp(_make_realistic_car_scene_rgb(256, 256))
    with pytest.raises(EmbeddingConfigurationError):
        siglip_provider.compute_embedding(sample_webp)

    with pytest.raises(EmbeddingConfigurationError):
        create_embedding_provider(Settings(embedding_provider="proveedor_inexistente"))


async def test_pgvector_hnsw_detects_cropped_brightened_fraud_and_same_claim_exclusion(
    tmp_path: Path,
) -> None:
    """Valida EXC-03 real en pgvector (>= 0.88), exclusión del mismo claim y escena distinta."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    storage = LocalStorageAdapter(base_path=tmp_path / "storage_fraud")
    provider = create_embedding_provider(Settings(embedding_provider="perceptual_768"))

    tenant_id = uuid4()
    poliza_id = uuid4()
    vehiculo_1_id = uuid4()
    vehiculo_2_id = uuid4()
    claim_orig_id = uuid4()
    claim_dup_id = uuid4()
    claim_distinct_id = uuid4()
    suffix = tenant_id.hex[:8]
    now = datetime.now(UTC)

    orig_rgb = _make_realistic_car_scene_rgb()
    orig_webp = _encode_webp(orig_rgb)
    cropped_bright_webp = _encode_webp(_crop_5_percent_and_brighten(orig_rgb))
    distinct_webp = _encode_webp(_make_distinct_scene_rgb())

    orig_embedding = provider.compute_embedding(orig_webp)

    try:
        async with session_factory() as session, session.begin():
            session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"fraud-test-{suffix}",
                        nombre="Aseguradora Antifraude Test",
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-FRD-{suffix}",
                        asegurado_nombre="Asegurado Test",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("18000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("120000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Vehiculo(
                        id=vehiculo_1_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8AD2C5F2931{suffix[:6].upper()}",
                        patente=f"AF{suffix[:3].upper()}01",
                        marca="Peugeot",
                        modelo="208",
                        anio=2023,
                    ),
                    Vehiculo(
                        id=vehiculo_2_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        vin=f"8AD2C5F2932{suffix[:6].upper()}",
                        patente=f"AF{suffix[:3].upper()}02",
                        marca="Fiat",
                        modelo="Cronos",
                        anio=2024,
                    ),
                    Siniestro(
                        id=claim_orig_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_1_id,
                        numero_siniestro=f"#FRD-ORIG-{suffix}",
                        estado=SiniestroEstado.EVIDENCIA_CARGADA,
                        fecha_ocurrencia=now - timedelta(days=5),
                        fecha_denuncia=now - timedelta(days=4),
                        sla_vencimiento_art56=now + timedelta(days=26),
                        relato_denuncia="Impacto frontal derecho en intersección.",
                    ),
                    Siniestro(
                        id=claim_dup_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_2_id,
                        numero_siniestro=f"#FRD-DUP-{suffix}",
                        estado=SiniestroEstado.EVIDENCIA_CARGADA,
                        fecha_ocurrencia=now - timedelta(days=2),
                        fecha_denuncia=now - timedelta(days=1),
                        sla_vencimiento_art56=now + timedelta(days=29),
                        relato_denuncia="Choque frontal con foto reciclada y recortada.",
                    ),
                    Siniestro(
                        id=claim_distinct_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_2_id,
                        numero_siniestro=f"#FRD-DIST-{suffix}",
                        estado=SiniestroEstado.EVIDENCIA_CARGADA,
                        fecha_ocurrencia=now - timedelta(days=1),
                        fecha_denuncia=now,
                        sla_vencimiento_art56=now + timedelta(days=30),
                        relato_denuncia="Daño distinto en panel lateral trasero.",
                    ),
                ]
            )
            await session.flush()

            # 1. Dos fotos idénticas dentro del MISMO siniestro original (regla de exclusión)
            foto_orig_1 = await _persist_claim_photo(
                session,
                storage=storage,
                tenant_id=tenant_id,
                claim_id=claim_orig_id,
                webp_bytes=orig_webp,
                embedding=orig_embedding,
                angulo=AnguloFoto.FRONTAL,
            )
            await _persist_claim_photo(
                session,
                storage=storage,
                tenant_id=tenant_id,
                claim_id=claim_orig_id,
                webp_bytes=orig_webp,
                embedding=orig_embedding,
                angulo=AnguloFoto.DETALLE_DANO,
            )
            # 2. Foto recortada 5% + brillo alterado en claim_dup (sin embedding previo)
            foto_dup = await _persist_claim_photo(
                session,
                storage=storage,
                tenant_id=tenant_id,
                claim_id=claim_dup_id,
                webp_bytes=cropped_bright_webp,
                embedding=None,
                angulo=AnguloFoto.FRONTAL,
            )
            # 3. Foto de escena completamente distinta en claim_distinct (sin embedding previo)
            await _persist_claim_photo(
                session,
                storage=storage,
                tenant_id=tenant_id,
                claim_id=claim_distinct_id,
                webp_bytes=distinct_webp,
                embedding=None,
                angulo=AnguloFoto.TRASERA,
            )

        # Paso A: Exclusión estricta del mismo claim_id sobre claim_orig (2 fotos idénticas)
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_id)
            claim_orig = (
                await session.execute(
                    select(Siniestro)
                    .options(selectinload(Siniestro.fotos))
                    .where(Siniestro.id == claim_orig_id)
                )
            ).scalar_one()

            same_claim_res = await compute_and_screen_claim_photos(
                session,
                storage,
                provider,
                claim_orig,
            )
            assert same_claim_res.duplicate_detected is False
            assert same_claim_res.twin_claim_id is None
            assert same_claim_res.matched_photo_id is None
            assert same_claim_res.max_cosine_similarity == Decimal("0.0000")
            assert claim_orig.flag_sospecha_fraude is False
            assert claim_orig.twin_claim_id is None

        # Paso B: Escena distinta en claim_distinct NO supera 0.88 (ejecutado antes de poblar dup)
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_id)
            claim_distinct = (
                await session.execute(
                    select(Siniestro)
                    .options(selectinload(Siniestro.fotos))
                    .where(Siniestro.id == claim_distinct_id)
                )
            ).scalar_one()

            distinct_res = await compute_and_screen_claim_photos(
                session,
                storage,
                provider,
                claim_distinct,
            )
            assert distinct_res.duplicate_detected is False
            assert distinct_res.max_cosine_similarity < Decimal("0.88")
            assert distinct_res.twin_claim_id is None
            assert claim_distinct.flag_sospecha_fraude is False

        # Paso C: Foto recortada 5% + brillo alterado en claim_dup dispara EXC-03 vs claim_orig
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_id)
            claim_dup = (
                await session.execute(
                    select(Siniestro)
                    .options(selectinload(Siniestro.fotos))
                    .where(Siniestro.id == claim_dup_id)
                )
            ).scalar_one()

            fraud_res = await compute_and_screen_claim_photos(
                session,
                storage,
                provider,
                claim_dup,
            )
            assert fraud_res.evaluated_photos == 1
            assert fraud_res.duplicate_detected is True
            assert fraud_res.max_cosine_similarity >= Decimal("0.88")
            assert fraud_res.twin_claim_id == claim_orig_id
            assert fraud_res.matched_photo_id is not None
            assert fraud_res.matched_photo_id in {
                foto_orig_1.id,
                *[m.foto_id for m in fraud_res.matches if m.claim_id == claim_orig_id],
            }
            assert claim_dup.flag_sospecha_fraude is True
            assert claim_dup.twin_claim_id == claim_orig_id

        # Verificar persistencia del embedding calculado y flags en base de datos
        async with session_factory() as verify_session:
            await set_tenant_context(verify_session, tenant_id)
            persisted_foto_dup = (
                await verify_session.execute(
                    select(FotoSiniestro).where(FotoSiniestro.id == foto_dup.id)
                )
            ).scalar_one()
            assert persisted_foto_dup.embedding_siglip_768 is not None
            assert len(persisted_foto_dup.embedding_siglip_768) == 768

            persisted_claim_dup = (
                await verify_session.execute(
                    select(Siniestro).where(Siniestro.id == claim_dup_id)
                )
            ).scalar_one()
            assert persisted_claim_dup.flag_sospecha_fraude is True
            assert persisted_claim_dup.twin_claim_id == claim_orig_id

            # Re-evaluar el siniestro original no debe auto-bloquearse contra su gemelo
            reloaded_orig = (
                await verify_session.execute(
                    select(Siniestro)
                    .options(selectinload(Siniestro.fotos))
                    .where(Siniestro.id == claim_orig_id)
                )
            ).scalar_one()
            recheck_orig = await compute_and_screen_claim_photos(
                verify_session,
                storage,
                provider,
                reloaded_orig,
            )
            assert recheck_orig.duplicate_detected is False
            assert recheck_orig.twin_claim_id is None
            assert reloaded_orig.flag_sospecha_fraude is False
            assert reloaded_orig.twin_claim_id is None
    finally:
        await _cleanup_tenants_and_role(session_factory, [tenant_id])
        await engine.dispose()


async def test_pgvector_rls_isolates_identical_photo_across_tenants(tmp_path: Path) -> None:
    """Valida bajo rol NOSUPERUSER NOBYPASSRLS que Tenant A no cruza fotos de Tenant B."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    storage = LocalStorageAdapter(base_path=tmp_path / "storage_rls")
    provider = create_embedding_provider(Settings(embedding_provider="perceptual_768"))

    role_name = f"visio_vec_rls_{uuid4().hex[:8]}"
    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    poliza_a_id = uuid4()
    poliza_b_id = uuid4()
    vehiculo_a_id = uuid4()
    vehiculo_b_id = uuid4()
    claim_a_id = uuid4()
    claim_b_id = uuid4()
    now = datetime.now(UTC)

    shared_webp = _encode_webp(_make_realistic_car_scene_rgb())
    shared_embedding = provider.compute_embedding(shared_webp)

    try:
        async with session_factory() as setup_session, setup_session.begin():
            await setup_session.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role_name}') THEN
                            CREATE ROLE {role_name} NOLOGIN NOSUPERUSER NOBYPASSRLS;
                        END IF;
                    END
                    $$;
                    """
                )
            )
            await setup_session.execute(text(f"GRANT USAGE ON SCHEMA public TO {role_name}"))
            await setup_session.execute(
                text(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                    f"TO {role_name}"
                )
            )

            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_a_id,
                        slug=f"vec-rls-a-{tenant_a_id.hex[:8]}",
                        nombre="Tenant Vector A",
                    ),
                    Tenant(
                        id=tenant_b_id,
                        slug=f"vec-rls-b-{tenant_b_id.hex[:8]}",
                        nombre="Tenant Vector B",
                    ),
                    Poliza(
                        id=poliza_a_id,
                        tenant_id=tenant_a_id,
                        numero_poliza=f"POL-VA-{tenant_a_id.hex[:6]}",
                        asegurado_nombre="Asegurado A",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("10000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=10),
                        vigencia_hasta=now + timedelta(days=355),
                    ),
                    Poliza(
                        id=poliza_b_id,
                        tenant_id=tenant_b_id,
                        numero_poliza=f"POL-VB-{tenant_b_id.hex[:6]}",
                        asegurado_nombre="Asegurado B",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("10000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=10),
                        vigencia_hasta=now + timedelta(days=355),
                    ),
                    Vehiculo(
                        id=vehiculo_a_id,
                        tenant_id=tenant_a_id,
                        poliza_id=poliza_a_id,
                        vin=f"8AD2C5F2941{tenant_a_id.hex[:6].upper()}",
                        patente=f"RA{tenant_a_id.hex[:3].upper()}01",
                        marca="Peugeot",
                        modelo="208",
                        anio=2023,
                    ),
                    Vehiculo(
                        id=vehiculo_b_id,
                        tenant_id=tenant_b_id,
                        poliza_id=poliza_b_id,
                        vin=f"8AD2C5F2942{tenant_b_id.hex[:6].upper()}",
                        patente=f"RB{tenant_b_id.hex[:3].upper()}02",
                        marca="Peugeot",
                        modelo="208",
                        anio=2023,
                    ),
                    Siniestro(
                        id=claim_a_id,
                        tenant_id=tenant_a_id,
                        vehiculo_id=vehiculo_a_id,
                        numero_siniestro=f"#RLS-A-{tenant_a_id.hex[:6]}",
                        estado=SiniestroEstado.EVIDENCIA_CARGADA,
                        fecha_ocurrencia=now - timedelta(days=2),
                        fecha_denuncia=now - timedelta(days=1),
                        sla_vencimiento_art56=now + timedelta(days=29),
                        relato_denuncia="Siniestro en Tenant A.",
                    ),
                    Siniestro(
                        id=claim_b_id,
                        tenant_id=tenant_b_id,
                        vehiculo_id=vehiculo_b_id,
                        numero_siniestro=f"#RLS-B-{tenant_b_id.hex[:6]}",
                        estado=SiniestroEstado.EVIDENCIA_CARGADA,
                        fecha_ocurrencia=now - timedelta(days=3),
                        fecha_denuncia=now - timedelta(days=2),
                        sla_vencimiento_art56=now + timedelta(days=28),
                        relato_denuncia="Siniestro con foto idéntica en Tenant B.",
                    ),
                ]
            )
            await setup_session.flush()

            # Foto exacta en Tenant B con embedding ya persistido
            await _persist_claim_photo(
                setup_session,
                storage=storage,
                tenant_id=tenant_b_id,
                claim_id=claim_b_id,
                webp_bytes=shared_webp,
                embedding=shared_embedding,
            )
            # Foto idéntica en Tenant A (sin embedding previo)
            await _persist_claim_photo(
                setup_session,
                storage=storage,
                tenant_id=tenant_a_id,
                claim_id=claim_a_id,
                webp_bytes=shared_webp,
                embedding=None,
            )

        # Ejecutar screening y búsqueda directa bajo rol no-superuser acotado a Tenant A
        async with session_factory() as rls_session, rls_session.begin():
            await rls_session.execute(text(f"SET LOCAL ROLE {role_name}"))
            await set_tenant_context(rls_session, tenant_a_id)

            direct_matches = await search_similar_claim_photos(
                rls_session,
                tenant_id=tenant_a_id,
                claim_id=claim_a_id,
                target_embedding=shared_embedding,
            )
            assert direct_matches == []

            claim_a = (
                await rls_session.execute(
                    select(Siniestro)
                    .options(selectinload(Siniestro.fotos))
                    .where(Siniestro.id == claim_a_id)
                )
            ).scalar_one()
            rls_result = await compute_and_screen_claim_photos(
                rls_session,
                storage,
                provider,
                claim_a,
            )
            assert rls_result.duplicate_detected is False
            assert rls_result.twin_claim_id is None
            assert rls_result.matched_photo_id is None
            assert rls_result.matches == ()
            assert claim_a.flag_sospecha_fraude is False
            assert claim_a.twin_claim_id is None
    finally:
        await _cleanup_tenants_and_role(
            session_factory,
            [tenant_a_id, tenant_b_id],
            role_name=role_name,
        )
        await engine.dispose()


async def test_hnsw_index_latency_under_500ms_and_timeout_reset() -> None:
    """Verifica existencia de índice HNSW, latencia < 500 ms y restauración de statement_timeout."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    provider = create_embedding_provider(Settings(embedding_provider="perceptual_768"))
    target_vec = provider.compute_embedding(_encode_webp(_make_realistic_car_scene_rgb(256, 256)))

    try:
        async with session_factory() as session, session.begin():
            indexdef = (
                await session.execute(
                    text(
                        """
                        SELECT indexdef
                        FROM pg_indexes
                        WHERE schemaname = 'public'
                          AND tablename = 'fotos_siniestro'
                          AND indexname = 'ix_fotos_siniestro_embedding_siglip_768_hnsw'
                        """
                    )
                )
            ).scalar_one_or_none()
            assert indexdef is not None
            assert "using hnsw" in indexdef.lower()
            assert "vector_cosine_ops" in indexdef.lower()

            # Warmup de caché de planos/índice antes de medir latencia
            await search_similar_claim_photos(
                session,
                tenant_id=uuid4(),
                claim_id=uuid4(),
                target_embedding=target_vec,
            )

            t0 = time.perf_counter()
            await search_similar_claim_photos(
                session,
                tenant_id=uuid4(),
                claim_id=uuid4(),
                target_embedding=target_vec,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert elapsed_ms < 500.0, f"Búsqueda pgvector demoró {elapsed_ms:.2f} ms (>= 500 ms)"

            timeout_after = (
                await session.execute(text("SHOW statement_timeout"))
            ).scalar_one()
            assert timeout_after == "0"
    finally:
        await engine.dispose()


async def test_search_similar_claim_photos_savepoint_survives_timeout_and_restores_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tras timeout real en PostgreSQL, SAVEPOINT preserva la transacción y restaura timeout."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    provider = create_embedding_provider(Settings(embedding_provider="perceptual_768"))
    target_vec = provider.compute_embedding(_encode_webp(_make_realistic_car_scene_rgb(256, 256)))

    try:
        async with session_factory() as session, session.begin():
            await session.execute(text("SET LOCAL statement_timeout = '15s'"))
            orig_execute = session.execute

            async def _slow_hnsw_execute(clause, *args, **kwargs):
                if "fotos_siniestro" in str(clause):
                    return await orig_execute(text("SELECT pg_sleep(0.75)"))
                return await orig_execute(clause, *args, **kwargs)

            monkeypatch.setattr(session, "execute", _slow_hnsw_execute)

            with pytest.raises(ScreeningTimeoutError):
                await search_similar_claim_photos(
                    session,
                    tenant_id=uuid4(),
                    claim_id=uuid4(),
                    target_embedding=target_vec,
                )

            monkeypatch.undo()
            alive_check = (await session.execute(text("SELECT 1"))).scalar_one()
            assert alive_check == 1
            timeout_after = (await session.execute(text("SHOW statement_timeout"))).scalar_one()
            assert timeout_after == "15s"
    finally:
        await engine.dispose()
