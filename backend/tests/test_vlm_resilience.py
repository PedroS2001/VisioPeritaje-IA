"""Pruebas de casos borde para el orquestador VLM resiliente, Circuit Breaker, FinOps y DLQ."""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AnguloFoto,
    DeteccionPiezaIA,
    DictamenPericialIA,
    FotoInspeccionPrevia,
    FotoSiniestro,
    FranquiciaTipo,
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
from app.schemas.vision import VisionDamageAssessmentResponse
from app.services.embeddings import ScreeningTimeoutError
from app.services.storage import StorageError, StorageObjectNotFoundError, get_storage_adapter
from app.services.vlm import (
    DLQ_VLM_FAILED_KEY,
    MockVLMProvider,
    VLMAnalysisRequest,
    VLMProviderInterface,
    VLMProviderResult,
    VLMRateLimitError,
    VLMUpstreamServerError,
    create_vlm_orchestrator,
    quantize_usd,
    wait_exponential_full_jitter,
)

_FORBIDDEN_MONETARY_KEYS = {
    "precio",
    "price",
    "monto",
    "costo_reparacion",
    "costo_repuesto_cotizado",
    "costo_mano_obra_cotizado",
    "subtotal_item_cotizado",
    "total_presupuestado",
    "total_baremo_cesvi",
    "monto_franquicia_aplicada",
    "monto_a_indemnizar_neto",
    "horas_chapa",
    "panos_pintura",
    "franquicia",
    "total_ars",
}


class _ScriptedVLMProvider(VLMProviderInterface):
    """Proveedor VLM determinístico para simular fallos, reintentos, costos y tiers."""

    def __init__(
        self,
        *,
        backend_name: str = "gemini",
        model_name: str = "gemini-3-flash-preview",
        outcomes: Sequence[Exception | Literal["delegate_mock"]] = (),
        fixed_cost_usd: Decimal | None = None,
        repeat_last: bool = False,
        settings: Settings | None = None,
    ) -> None:
        self._backend_name = backend_name
        self.model_name = model_name
        self._outcomes = list(outcomes)
        self._fixed_cost_usd = fixed_cost_usd
        self._repeat_last = repeat_last
        self._mock = MockVLMProvider(settings=settings)
        self.calls = 0
        self.recorded_requests: list[VLMAnalysisRequest] = []

    @property
    def backend_name(self) -> str:
        return self._backend_name

    def estimate_cost_usd(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        tier: Literal["TIER_1", "TIER_2"] | VlmModelTier = "TIER_1",
    ) -> Decimal:
        if self._fixed_cost_usd is not None:
            return quantize_usd(self._fixed_cost_usd)
        return self._mock.estimate_cost_usd(prompt_tokens, completion_tokens, tier=tier)

    async def analyze_damage(self, request: VLMAnalysisRequest) -> VLMProviderResult:
        self.calls += 1
        self.recorded_requests.append(request)

        if self._outcomes:
            if len(self._outcomes) > 1 or not self._repeat_last:
                outcome = self._outcomes.pop(0)
            else:
                outcome = self._outcomes[0]
            if isinstance(outcome, Exception):
                raise outcome

        mock_result = await self._mock.analyze_damage(request)
        cost = (
            quantize_usd(self._fixed_cost_usd)
            if self._fixed_cost_usd is not None
            else mock_result.estimated_cost_usd
        )
        tier_enum = (
            VlmModelTier.TIER_2_PRO_V25
            if request.tier == "TIER_2" and self._backend_name == "gemini"
            else (
                VlmModelTier.TIER_1_FLASH_V25
                if self._backend_name == "gemini"
                else mock_result.vlm_model_tier
            )
        )
        return VLMProviderResult(
            perception=mock_result.perception,
            vlm_backend=self._backend_name,
            vlm_model_tier=tier_enum,
            vlm_model_name=self.model_name,
            latency_ms=mock_result.latency_ms,
            tokens_usage=mock_result.tokens_usage,
            estimated_cost_usd=cost,
            raw_response=mock_result.raw_response,
        )


def _make_realistic_car_scene_rgb(width: int = 1024, height: int = 1024) -> np.ndarray:
    """Genera escena vehicular sintética nítida, bien iluminada y apta para pgvector HNSW."""
    y_grad = np.linspace(135, 220, height, dtype=np.uint8)[:, None]
    x_grad = np.linspace(30, 80, width, dtype=np.uint8)[None, :]
    canvas = np.empty((height, width, 3), dtype=np.uint8)
    canvas[:, :, 0] = np.clip(y_grad - 20 + x_grad // 3, 0, 255).astype(np.uint8)
    canvas[:, :, 1] = np.clip(y_grad - 5 + x_grad // 4, 0, 255).astype(np.uint8)
    canvas[:, :, 2] = np.clip(y_grad + 15, 0, 255).astype(np.uint8)

    pil = Image.fromarray(canvas, mode="RGB")
    draw = ImageDraw.Draw(pil)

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


def _encode_jpeg(rgb: np.ndarray, *, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _crop_5_percent_and_brighten_rgb(rgb: np.ndarray) -> np.ndarray:
    """Recorta 5% por borde y altera brillo (+30 y factor 1.2) manteniendo 1024x1024."""
    h, w = rgb.shape[:2]
    margin_y = max(1, int(round(h * 0.05)))
    margin_x = max(1, int(round(w * 0.05)))
    cropped = rgb[margin_y : h - margin_y, margin_x : w - margin_x]
    bright = np.clip(cropped.astype(np.float32) * 1.2 + 30.0, 0.0, 255.0).astype(np.uint8)
    resized = Image.fromarray(bright, mode="RGB").resize((w, h), Image.Resampling.LANCZOS)
    return np.array(resized, dtype=np.uint8, copy=True)


def _collect_dict_keys(node: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(node, dict):
        for key, val in node.items():
            keys.add(str(key))
            keys.update(_collect_dict_keys(val))
    elif isinstance(node, list):
        for item in node:
            keys.update(_collect_dict_keys(item))
    return keys


async def _cleanup_test_tenant(session_factory, tenant_id: UUID) -> None:
    """Elimina en orden seguro todas las filas del tenant de prueba."""
    async with session_factory() as session, session.begin():
        await session.execute(
            text("DELETE FROM detecciones_pieza_ia WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM dictamenes_periciales_ia WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM fotos_siniestro WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM fotos_inspeccion_previa WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("DELETE FROM items_presupuesto_taller WHERE tenant_id = :tid"),
            {"tid": tenant_id},
        )
        await session.execute(
            text("DELETE FROM presupuestos_taller WHERE tenant_id = :tid"), {"tid": tenant_id}
        )
        await session.execute(
            text("UPDATE siniestros SET twin_claim_id = NULL WHERE tenant_id = :tid"),
            {"tid": tenant_id},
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


async def _cleanup_redis_keys(
    redis_client: Any,
    *,
    backends: Sequence[str] = (),
    tenant_ids: Sequence[UUID] = (),
    job_ids: Sequence[str] = (),
    clear_dlq: bool = False,
) -> None:
    """Limpia claves cb:vlm:*, finops:*, job:* y dlq:vlm_failed en Redis."""
    if redis_client is None:
        return

    keys_to_delete: list[str] = []
    for backend in backends:
        async for key in redis_client.scan_iter(match=f"cb:vlm:{backend}:*"):
            keys_to_delete.append(key)
    for tid in tenant_ids:
        async for key in redis_client.scan_iter(match=f"finops:claim_cost_usd:{tid}:*"):
            keys_to_delete.append(key)
        async for key in redis_client.scan_iter(match=f"finops:daily_cost_usd:{tid}:*"):
            keys_to_delete.append(key)
    for jid in job_ids:
        keys_to_delete.append(f"job:{jid}")
    if clear_dlq:
        keys_to_delete.append(DLQ_VLM_FAILED_KEY)

    if keys_to_delete:
        await redis_client.delete(*keys_to_delete)


async def _seed_claim_actor(
    session_factory,
    *,
    tenant_id: UUID,
    suffix: str,
    password: str,
) -> tuple[str, str, UUID, UUID]:
    """Crea tenant, 2 talleres, póliza vigente y 2 vehículos para pruebas aisladas."""
    taller_1_id = uuid4()
    taller_2_id = uuid4()
    poliza_id = uuid4()
    vehiculo_1_id = uuid4()
    vehiculo_2_id = uuid4()
    pw_hash = hash_password(password)
    now = datetime.now(UTC)

    taller_1_email = f"taller1-{suffix}@visioperitaje.ar"
    taller_2_email = f"taller2-{suffix}@visioperitaje.ar"

    async with session_factory() as session, session.begin():
        session.add_all(
            [
                Tenant(
                    id=tenant_id,
                    slug=f"vlm-res-{suffix}",
                    nombre="Aseguradora VLM Resiliencia SA",
                    activo=True,
                ),
                User(
                    id=taller_1_id,
                    tenant_id=tenant_id,
                    email=taller_1_email,
                    password_hash=pw_hash,
                    nombre_completo="Perito Resiliencia 1",
                    rol=UserRole.PERITO_AUDITOR,
                    taller_codigo="TAL-R1",
                    activo=True,
                ),
                User(
                    id=taller_2_id,
                    tenant_id=tenant_id,
                    email=taller_2_email,
                    password_hash=pw_hash,
                    nombre_completo="Taller Resiliencia 2",
                    rol=UserRole.TALLER,
                    taller_codigo="TAL-R2",
                    activo=True,
                ),
                Poliza(
                    id=poliza_id,
                    tenant_id=tenant_id,
                    numero_poliza=f"POL-VLM-{suffix}",
                    asegurado_nombre="Asegurado Resiliencia",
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
                    vin=f"8AD2C5F2941{suffix[:6].upper()}",
                    patente=f"VR{suffix[:3].upper()}01",
                    marca="Peugeot",
                    modelo="208",
                    version="Feline",
                    anio=2023,
                ),
                Vehiculo(
                    id=vehiculo_2_id,
                    tenant_id=tenant_id,
                    poliza_id=poliza_id,
                    vin=f"8AD2C5F2942{suffix[:6].upper()}",
                    patente=f"VR{suffix[:3].upper()}02",
                    marca="Fiat",
                    modelo="Cronos",
                    version="Precision",
                    anio=2024,
                ),
            ]
        )
    return taller_1_email, taller_2_email, vehiculo_1_id, vehiculo_2_id


# --- 1. Barrera Forense Costo USD 0 (HTTP 422) ---


async def test_forensic_zero_cost_barrier_blocks_unvalidated_claims_with_422(
    tmp_path: Path,
) -> None:
    """Sin fotos válidas o con validacion_forense_ok=False retorna 422 y 0 llamadas VLM."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_barrier"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "Barrier#2026"
    now = datetime.now(UTC)

    spy_provider = _ScriptedVLMProvider(backend_name=f"spy_{suffix}", settings=test_settings)
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )

        async with app.router.lifespan_context(app):
            app.state.vlm_orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=spy_provider,
                embedding_provider=app.state.embedding_provider,
                redis_client=app.state.redis_client,
            )

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_email, "password": pw}
                    )
                ).json()["access_token"]

                # Caso A: Siniestro en BORRADOR sin fotos
                c1_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "vehiculo_id": str(vehiculo_1_id),
                        "fecha_ocurrencia": (now - timedelta(days=2)).isoformat(),
                        "relato_denuncia": "Siniestro sin evidencia fotográfica cargada.",
                    },
                )
                assert c1_res.status_code == 201
                claim_1_id = UUID(c1_res.json()["id"])
                assert c1_res.json()["estado"] == SiniestroEstado.BORRADOR.value

                analyze_1 = await client.post(
                    f"/v1/claims/{claim_1_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert analyze_1.status_code == 422

                # Caso B: Siniestro con foto marcada validacion_forense_ok=False
                c2_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "vehiculo_id": str(vehiculo_1_id),
                        "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": "Siniestro con fotografía rechazada forense.",
                    },
                )
                assert c2_res.status_code == 201
                claim_2_id = UUID(c2_res.json()["id"])

                async with session_factory() as db_sess, db_sess.begin():
                    db_sess.add(
                        FotoSiniestro(
                            id=uuid4(),
                            tenant_id=tenant_id,
                            siniestro_id=claim_2_id,
                            angulo=AnguloFoto.FRONTAL.value,
                            s3_key_raw=f"{tenant_id}/{claim_2_id}/raw.jpg",
                            s3_key_webp_1024=f"{tenant_id}/{claim_2_id}/invalid.webp",
                            mime_type="image/webp",
                            tamano_bytes_raw=1024,
                            tamano_bytes_webp=512,
                            sha256_raw="a" * 64,
                            server_timestamp_utc=now,
                            varianza_laplaciano=Decimal("42.0000"),
                            brillo_medio=Decimal("20.0000"),
                            validacion_forense_ok=False,
                        )
                    )

                analyze_2 = await client.post(
                    f"/v1/claims/{claim_2_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert analyze_2.status_code == 422

        assert spy_provider.calls == 0

        async with session_factory() as check_sess:
            dictamen_count = (
                await check_sess.execute(
                    select(func.count())
                    .select_from(DictamenPericialIA)
                    .where(DictamenPericialIA.tenant_id == tenant_id)
                )
            ).scalar_one()
            assert dictamen_count == 0
    finally:
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


# --- 2. Reintentos HTTP 429 (EXC-04) ---


def test_wait_exponential_full_jitter_bounds_and_cap_8s() -> None:
    """Verifica min(8s, 2^n * 0.5s + rand(0, 1s)) para n=0..4 y cap exacto en 8.0s."""
    min_expected = [0.5, 1.0, 2.0, 4.0, 8.0]
    max_expected = [1.5, 2.0, 3.0, 5.0, 8.0]

    for attempt in range(5):
        low = wait_exponential_full_jitter(attempt, rng=lambda _a, _b: 0.0)
        high = wait_exponential_full_jitter(attempt, rng=lambda _a, _b: 1.0)
        assert low == pytest.approx(min_expected[attempt])
        assert high == pytest.approx(max_expected[attempt])

        for _ in range(30):
            sample = wait_exponential_full_jitter(attempt)
            assert 0.5 <= sample <= 8.0
            assert min_expected[attempt] <= sample <= max_expected[attempt]
            if attempt == 4:
                assert sample == 8.0


async def test_retry_429_backoff_succeeds_on_third_attempt(tmp_path: Path) -> None:
    """Dos HTTP 429 consecutivos seguidos de éxito en el 3.er intento persisten dictamen."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_retry429"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "Retry429#2026"
    now = datetime.now(UTC)
    backend = f"retry429_{suffix}"
    job_ids: list[str] = []

    provider_429 = _ScriptedVLMProvider(
        backend_name=backend,
        model_name="gemini-3-flash-preview",
        outcomes=[
            VLMRateLimitError("HTTP 429 intento 1", retry_after_seconds=0.1),
            VLMRateLimitError("HTTP 429 intento 2", retry_after_seconds=0.2),
            "delegate_mock",
        ],
        settings=test_settings,
    )
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            await _cleanup_redis_keys(
                app.state.redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
            )
            app.state.vlm_orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=provider_429,
                embedding_provider=app.state.embedding_provider,
                redis_client=app.state.redis_client,
                retry_wait_multiplier=0.001,
                max_retries=3,
            )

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
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Impacto frontal izquierdo con reintentos 429.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert res.status_code == 200
                body = res.json()
                assert provider_429.calls == 3
                assert body["claim_status"] == SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value
                assert body["dictamen_id"] is not None
                assert body["ai_execution_telemetry"]["fallback_triggered"] is False
                assert body["ai_execution_telemetry"]["circuit_breaker_state"] == "CLOSED"

                dictamen_id = UUID(body["dictamen_id"])
                async with session_factory() as check_sess:
                    dictamen = (
                        await check_sess.execute(
                            select(DictamenPericialIA).where(DictamenPericialIA.id == dictamen_id)
                        )
                    ).scalar_one_or_none()
                    assert dictamen is not None
                    assert dictamen.vlm_backend == backend
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


# --- 3. Circuit Breaker + DLQ (EXC-05) ---


async def test_circuit_breaker_5_failures_opens_redis_and_6th_enqueues_dlq(
    tmp_path: Path,
) -> None:
    """5 fallos consecutivos abren CB en Redis; la 6.ª petición no llama al VLM y va a DLQ."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_cb"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "CbDlq#2026"
    now = datetime.now(UTC)
    backend = f"cb_{suffix}"
    job_ids: list[str] = []

    failing_provider = _ScriptedVLMProvider(
        backend_name=backend,
        model_name="gemini-3-flash-preview",
        outcomes=[VLMUpstreamServerError("Servicio VLM no disponible 503", status_code=503)],
        repeat_last=True,
        settings=test_settings,
    )
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            redis_client = app.state.redis_client
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                clear_dlq=True,
            )

            orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=failing_provider,
                embedding_provider=app.state.embedding_provider,
                failover_provider=None,
                redis_client=redis_client,
                retry_wait_multiplier=0.001,
                max_retries=0,
            )
            app.state.vlm_orchestrator = orchestrator

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_email, "password": pw}
                    )
                ).json()["access_token"]

                claim_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "vehiculo_id": str(vehiculo_1_id),
                        "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": "Prueba apertura de Circuit Breaker y DLQ.",
                    },
                )
                assert claim_res.status_code == 201
                claim_id = claim_res.json()["id"]
                original_sla = datetime.fromisoformat(claim_res.json()["sla_vencimiento_art56"])

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                # Primeros 5 fallos consecutivos -> al 5.º fallo el CB pasa a OPEN en Redis
                for attempt_idx in range(1, 6):
                    fail_res = await client.post(
                        f"/v1/claims/{claim_id}/analyze-damage",
                        headers={"Authorization": f"Bearer {token}"},
                        json={"prefer_failover": False},
                    )
                    assert fail_res.status_code == 200
                    fail_body = fail_res.json()
                    expected_cb = "OPEN" if attempt_idx == 5 else "CLOSED"
                    telemetry_i = fail_body["ai_execution_telemetry"]
                    assert telemetry_i["circuit_breaker_state"] == expected_cb
                    assert (
                        fail_body["claim_status"]
                        == SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
                    )

                assert failing_provider.calls == 5
                assert await orchestrator.circuit_breaker.get_state(backend) == "OPEN"
                assert await redis_client.get(f"cb:vlm:{backend}:open_until") is not None

                # Limpiar DLQ previo para inspeccionar limpiamente el encolado de la 6.ª petición
                await redis_client.delete(DLQ_VLM_FAILED_KEY)

                # 6.ª solicitud con CB OPEN: 0 llamadas al primario + DLQ + DERIVADO_PERITAJE_MANUAL
                sixth_res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"prefer_failover": False},
                )
                assert sixth_res.status_code == 200
                sixth_body = sixth_res.json()

                assert failing_provider.calls == 5  # 0 llamadas adicionales
                assert sixth_body["dictamen_id"] is None
                assert sixth_body["claim_status"] == SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
                telemetry = sixth_body["ai_execution_telemetry"]
                assert telemetry["circuit_breaker_state"] == "OPEN"
                assert telemetry["fallback_triggered"] is True
                assert telemetry["degraded_reason"] == "CIRCUIT_BREAKER_OPEN"

                dlq_items = await redis_client.lrange(DLQ_VLM_FAILED_KEY, 0, -1)
                assert len(dlq_items) == 1
                dlq_payload = json.loads(dlq_items[0])
                assert dlq_payload["claim_id"] == claim_id
                assert dlq_payload["circuit_breaker_state"] == "OPEN"
                assert dlq_payload["reason"] == "CIRCUIT_BREAKER_OPEN"
                assert datetime.fromisoformat(dlq_payload["sla_vencimiento_art56"]) == original_sla

                async with session_factory() as check_sess:
                    siniestro = (
                        await check_sess.execute(
                            select(Siniestro).where(Siniestro.id == UUID(claim_id))
                        )
                    ).scalar_one()
                    assert siniestro.estado == SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
                    assert siniestro.sla_vencimiento_art56 == original_sla
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
                clear_dlq=True,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


# --- 4. Failover automático ---


async def test_automatic_failover_switches_to_healthy_secondary_provider(tmp_path: Path) -> None:
    """Ante fallo del primario, conmuta automáticamente al failover y persiste dictamen válido."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_failover"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "Failover#2026"
    now = datetime.now(UTC)
    primary_backend = f"pri_{suffix}"
    job_ids: list[str] = []

    primary_provider = _ScriptedVLMProvider(
        backend_name=primary_backend,
        outcomes=[VLMUpstreamServerError("Primary 503", status_code=503)],
        repeat_last=True,
        settings=test_settings,
    )
    failover_provider = MockVLMProvider(settings=test_settings)
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            redis_client = app.state.redis_client
            await _cleanup_redis_keys(
                redis_client,
                backends=(primary_backend, failover_provider.backend_name),
                tenant_ids=(tenant_id,),
            )

            app.state.vlm_orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=primary_provider,
                embedding_provider=app.state.embedding_provider,
                failover_provider=failover_provider,
                redis_client=redis_client,
                retry_wait_multiplier=0.001,
                max_retries=0,
            )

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
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Failover automático a proveedor secundario sano.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"prefer_failover": True},
                )
                assert res.status_code == 200
                body = res.json()

                assert primary_provider.calls == 1
                assert body["dictamen_id"] is not None
                assert body["claim_status"] == SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value
                telemetry = body["ai_execution_telemetry"]
                assert telemetry["fallback_triggered"] is True
                assert telemetry["vlm_backend"] == "mock"
                assert telemetry["degraded_reason"] == "VLM_PRIMARY_FAILOVER"

                dictamen_id = UUID(body["dictamen_id"])
                async with session_factory() as check_sess:
                    dictamen = (
                        await check_sess.execute(
                            select(DictamenPericialIA).where(DictamenPericialIA.id == dictamen_id)
                        )
                    ).scalar_one_or_none()
                    assert dictamen is not None
                    assert dictamen.vlm_backend == "mock"
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(primary_backend, failover_provider.backend_name),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


# --- 5. Tope FinOps USD 0.025/siniestro y degradación TIER_2 -> TIER_1 ---


async def test_finops_budget_downgrades_tier2_to_tier1_and_blocks_at_0025_usd(
    tmp_path: Path,
) -> None:
    """Con USD 0.018 previos degrada TIER_2->TIER_1; al llegar a USD 0.025 aborta sin llamar VLM."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_finops"),
            "llm_backend": "mock",
            "vlm_max_cost_per_claim_usd": Decimal("0.025"),
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "FinOps#2026"
    now = datetime.now(UTC)
    backend = f"fin_{suffix}"
    job_ids: list[str] = []

    recording_provider = _ScriptedVLMProvider(
        backend_name=backend,
        model_name="gemini-3-flash-preview",
        outcomes=["delegate_mock"],
        fixed_cost_usd=Decimal("0.007000"),
        repeat_last=True,
        settings=test_settings,
    )
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            redis_client = app.state.redis_client
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
            )

            app.state.vlm_orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=recording_provider,
                embedding_provider=app.state.embedding_provider,
                redis_client=redis_client,
            )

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
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": (
                                "Control FinOps degradación Tier 2 y tope USD 0.025."
                            ),
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                # Pre-cargar DictamenPericialIA con USD 0.018000 en el mismo siniestro
                async with session_factory() as db_sess, db_sess.begin():
                    db_sess.add(
                        DictamenPericialIA(
                            id=uuid4(),
                            tenant_id=tenant_id,
                            siniestro_id=UUID(claim_id),
                            vlm_backend=backend,
                            vlm_model_tier=VlmModelTier.TIER_1_FLASH_V25.value,
                            vlm_model_name="gemini-3-flash-preview",
                            latency_ms=800,
                            prompt_tokens=1000,
                            completion_tokens=200,
                            total_tokens=1200,
                            telemetry_estimated_cost_usd=Decimal("0.018000"),
                            max_cosine_similarity=Decimal("0.0000"),
                            duplicate_detected=False,
                            raw_structured_response_json={},
                        )
                    )

                # Solicitud 1: force_tier="TIER_2" -> degrada a TIER_1 (total USD 0.025000)
                downgrade_res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"force_tier": "TIER_2"},
                )
                assert downgrade_res.status_code == 200
                downgrade_body = downgrade_res.json()
                assert downgrade_body["dictamen_id"] is not None
                assert recording_provider.calls == 1
                assert recording_provider.recorded_requests[0].tier == "TIER_1"

                # Solicitud 2: acumulado >= USD 0.025000 -> aborta inferencia (0 llamadas VLM)
                quota_res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"force_tier": "TIER_1"},
                )
                assert quota_res.status_code == 200
                quota_body = quota_res.json()

                assert recording_provider.calls == 1  # 0 llamadas nuevas al VLM
                assert quota_body["dictamen_id"] is None
                assert (
                    quota_body["claim_status"]
                    == SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
                )
                quota_tel = quota_body["ai_execution_telemetry"]
                assert quota_tel["fallback_triggered"] is True
                assert quota_tel["degraded_reason"] == "EXCESO_CUOTA_TOKENS"
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


# --- 6. Flujo E2E completo POST /v1/claims/{claim_id}/analyze-damage ---


async def test_e2e_analyze_damage_persistence_preexistence_rbac_and_fraud_duplicate(
    tmp_path: Path,
) -> None:
    """Flujo E2E: upload-pack -> analyze-damage, preexistencia, BD, RBAC 403 y fraude pgvector."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_e2e"),
            "llm_backend": "mock",
            "embedding_provider": "perceptual_768",
            "fraud_cosine_threshold": 0.88,
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "E2eFlow#2026"
    now = datetime.now(UTC)
    job_ids: list[str] = []

    app = create_app(test_settings)

    try:
        taller_1_email, taller_2_email, vehiculo_1_id, vehiculo_2_id = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )

        # Pre-cargar foto de inspección previa (preexistencia en PIEZA_PARAGOLPES_DEL)
        async with session_factory() as db_sess, db_sess.begin():
            db_sess.add(
                FotoInspeccionPrevia(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    vehiculo_id=vehiculo_1_id,
                    angulo=AnguloFoto.FRONTAL.value,
                    storage_key_webp=f"onboarding/{vehiculo_1_id}/frontal.webp",
                    sha256_hash="b" * 64,
                    observaciones_alta="Vehículo con rayón previo en paragolpes delantero.",
                    danos_preexistentes_json=[
                        {
                            "piece_id": PieceCode.PIEZA_PARAGOLPES_DEL.value,
                            "observacion": "Rayón preexistente en esquina izquierda de paragolpes.",
                        }
                    ],
                    tomada_en=now - timedelta(days=45),
                )
            )

        car_rgb = _make_realistic_car_scene_rgb()
        orig_jpeg = _encode_jpeg(car_rgb)
        cropped_bright_jpeg = _encode_jpeg(_crop_5_percent_and_brighten_rgb(car_rgb))

        async with app.router.lifespan_context(app):
            redis_client = app.state.redis_client
            await _cleanup_redis_keys(
                redis_client,
                backends=("mock",),
                tenant_ids=(tenant_id,),
            )

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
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

                # 1. Crear siniestro 1 con presupuesto de taller
                c1_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_1_id),
                        "numero_siniestro": f"#E2E-{suffix}-1",
                        "fecha_ocurrencia": (now - timedelta(days=2)).isoformat(),
                        "relato_denuncia": (
                            "Colisión frontal en esquina con daño en guardabarros y paragolpes."
                        ),
                        "presupuesto_taller": {
                            "taller_nombre": "Taller Resiliencia 1",
                            "numero_presupuesto": f"PRES-{suffix}-1",
                            "items": [
                                {
                                    "codigo_pieza": PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                                    "descripcion_taller": (
                                        "Chapa y pintura guardabarros delantero izquierdo"
                                    ),
                                    "accion_cotizada": TechnicalAction.REPARAR_Y_PINTAR.value,
                                    "horas_chapa_cotizadas": "4.00",
                                    "panos_pintura_cotizados": "1.00",
                                    "costo_repuesto_cotizado": "0.00",
                                    "costo_mano_obra_cotizado": "220000.00",
                                    "subtotal_item_cotizado": "220000.00",
                                },
                                {
                                    "codigo_pieza": PieceCode.PIEZA_PARAGOLPES_DEL.value,
                                    "descripcion_taller": (
                                        "Reparación y pintura paragolpes delantero"
                                    ),
                                    "accion_cotizada": TechnicalAction.REPARAR_Y_PINTAR.value,
                                    "horas_chapa_cotizadas": "2.00",
                                    "panos_pintura_cotizados": "1.00",
                                    "costo_repuesto_cotizado": "0.00",
                                    "costo_mano_obra_cotizado": "120000.00",
                                    "subtotal_item_cotizado": "120000.00",
                                },
                            ],
                        },
                    },
                )
                assert c1_res.status_code == 201
                claim_1_id = c1_res.json()["id"]

                # Subir foto válida vía upload-pack (202)
                up_1 = await client.post(
                    f"/v1/claims/{claim_1_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    files=[("files", ("siniestro1.jpg", orig_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_1.status_code == 202
                job_ids.append(up_1.json()["job_id"])

                # RBAC: TALLER no puede ejecutar analyze-damage (ni ajeno ni propio) -> 403
                rbac_res = await client.post(
                    f"/v1/claims/{claim_1_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {t2_token}"},
                )
                assert rbac_res.status_code == 403

                c_taller_own = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {t2_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_2_id),
                        "numero_siniestro": f"#E2E-{suffix}-T2",
                        "fecha_ocurrencia": (now - timedelta(days=2)).isoformat(),
                        "relato_denuncia": (
                            "Siniestro propio de taller para verificar bloqueo de análisis IA."
                        ),
                    },
                )
                assert c_taller_own.status_code == 201
                taller_own_claim_id = c_taller_own.json()["id"]
                assert (
                    await client.post(
                        f"/v1/claims/{taller_own_claim_id}/analyze-damage",
                        headers={"Authorization": f"Bearer {t2_token}"},
                    )
                ).status_code == 403

                # Ejecutar analyze-damage sobre siniestro 1 -> HTTP 200
                an_1 = await client.post(
                    f"/v1/claims/{claim_1_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {t1_token}"},
                )
                assert an_1.status_code == 200
                body_1 = an_1.json()

                # Validar contrato VisionDamageAssessmentResponse (extra="forbid", 0 monetarios)
                parsed_1 = VisionDamageAssessmentResponse.model_validate(body_1)
                with pytest.raises(ValidationError):
                    VisionDamageAssessmentResponse.model_validate({**body_1, "precio": 100})
                response_keys = _collect_dict_keys(body_1)
                assert response_keys.isdisjoint(_FORBIDDEN_MONETARY_KEYS)

                assert parsed_1.dictamen_id is not None
                assert parsed_1.claim_status == SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA
                assert parsed_1.fraud_and_duplicate_screening.duplicate_detected is False

                by_piece = {item.piece_id: item for item in parsed_1.detected_damages}
                paragolpes_pre = by_piece[PieceCode.PIEZA_PARAGOLPES_DEL].preexistence_check
                guardabarros_pre = by_piece[
                    PieceCode.PIEZA_GUARDABARROS_DEL_IZQ
                ].preexistence_check
                assert paragolpes_pre.present_in_onboarding_photos is True
                assert guardabarros_pre.present_in_onboarding_photos is False

                # Verificar DictamenPericialIA y DeteccionPiezaIA persistidos en PostgreSQL
                async with session_factory() as check_sess:
                    dictamen_db = (
                        await check_sess.execute(
                            select(DictamenPericialIA)
                            .options(selectinload(DictamenPericialIA.detecciones))
                            .where(DictamenPericialIA.id == parsed_1.dictamen_id)
                        )
                    ).scalar_one_or_none()
                    assert dictamen_db is not None
                    detecciones_db = (
                        await check_sess.execute(
                            select(DeteccionPiezaIA).where(
                                DeteccionPiezaIA.dictamen_id == parsed_1.dictamen_id
                            )
                        )
                    ).scalars().all()
                    assert len(detecciones_db) == 2
                    det_by_piece = {d.codigo_pieza: d for d in detecciones_db}
                    assert (
                        det_by_piece[
                            PieceCode.PIEZA_PARAGOLPES_DEL.value
                        ].presente_en_inspeccion_previa
                        is True
                    )
                    assert (
                        det_by_piece[
                            PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value
                        ].presente_en_inspeccion_previa
                        is False
                    )

                # 2. Segundo siniestro con foto recortada 5% + brillo alterado -> fraude pgvector
                c2_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    json={
                        "vehiculo_id": str(vehiculo_2_id),
                        "numero_siniestro": f"#E2E-{suffix}-2",
                        "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                        "relato_denuncia": (
                            "Segundo siniestro con foto manipulada para probar EXC-03."
                        ),
                    },
                )
                assert c2_res.status_code == 201
                claim_2_id = c2_res.json()["id"]

                up_2 = await client.post(
                    f"/v1/claims/{claim_2_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {t1_token}"},
                    files=[("files", ("siniestro2_crop.jpg", cropped_bright_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_2.status_code == 202
                job_ids.append(up_2.json()["job_id"])

                an_2 = await client.post(
                    f"/v1/claims/{claim_2_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {t1_token}"},
                )
                assert an_2.status_code == 200
                parsed_2 = VisionDamageAssessmentResponse.model_validate(an_2.json())

                screening_2 = parsed_2.fraud_and_duplicate_screening
                assert screening_2.duplicate_detected is True
                assert screening_2.max_cosine_similarity >= Decimal("0.88")
                assert screening_2.twin_claim_id == UUID(claim_1_id)
                assert parsed_2.claim_status == SiniestroEstado.BLOQUEADO_ANTIFRAUDE

                async with session_factory() as fraud_sess:
                    siniestro_2 = (
                        await fraud_sess.execute(
                            select(Siniestro).where(Siniestro.id == UUID(claim_2_id))
                        )
                    ).scalar_one()
                    assert siniestro_2.estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
                    assert siniestro_2.flag_sospecha_fraude is True
                    assert siniestro_2.twin_claim_id == UUID(claim_1_id)
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=("mock",),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


# --- 7. Regresiones de máquina de estados, Storage, FinOps diario y pgvector timeout ---


@pytest.mark.parametrize(
    "blocked_state",
    [
        SiniestroEstado.LIQUIDADO_OFICIAL,
        SiniestroEstado.DESTRUCCION_TOTAL,
        SiniestroEstado.BLOQUEADO_ANTIFRAUDE,
        SiniestroEstado.RECHAZADO,
    ],
)
async def test_analyze_damage_rejects_final_or_blocked_states_with_409(
    tmp_path: Path,
    blocked_state: SiniestroEstado,
) -> None:
    """Re-analizar un siniestro en estado final o bloqueado devuelve HTTP 409 y 0 llamadas VLM."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / f"storage_409_{blocked_state.value}"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "State409#2026"
    now = datetime.now(UTC)
    job_ids: list[str] = []

    spy_provider = _ScriptedVLMProvider(backend_name=f"spy409_{suffix}", settings=test_settings)
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            app.state.vlm_orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=spy_provider,
                embedding_provider=app.state.embedding_provider,
                redis_client=app.state.redis_client,
            )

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
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Siniestro para validar HTTP 409 por estado.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                async with session_factory() as db_sess, db_sess.begin():
                    claim_obj = (
                        await db_sess.execute(
                            select(Siniestro).where(Siniestro.id == UUID(claim_id))
                        )
                    ).scalar_one()
                    claim_obj.estado = blocked_state.value

                res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert res.status_code == 409
                assert spy_provider.calls == 0
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(spy_provider.backend_name,),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_analyze_damage_maps_storage_errors_to_404_and_503(tmp_path: Path) -> None:
    """StorageObjectNotFoundError retorna HTTP 404 y StorageError retorna HTTP 503."""

    class _FailingStorageAdapter:
        def __init__(self, exc: Exception) -> None:
            self._exc = exc

        async def get_webp(self, storage_key: str):  # type: ignore[no-untyped-def]
            raise self._exc

    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_err"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "StorageErr#2026"
    now = datetime.now(UTC)
    job_ids: list[str] = []
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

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
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Prueba errores explícitos de storage.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                app.dependency_overrides[get_storage_adapter] = lambda: _FailingStorageAdapter(
                    StorageObjectNotFoundError("Objeto WebP faltante")
                )
                res_404 = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert res_404.status_code == 404

                app.dependency_overrides[get_storage_adapter] = lambda: _FailingStorageAdapter(
                    StorageError("MinIO no disponible")
                )
                res_503 = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert res_503.status_code == 503
                app.dependency_overrides.clear()
    finally:
        app.dependency_overrides.clear()
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=("mock",),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_finops_daily_budget_reads_postgres_when_redis_empty_and_uses_int_micros(
    tmp_path: Path,
) -> None:
    """Con Redis vacío, el techo diario consulta PostgreSQL y record_cost usa micros enteros."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_daily_pg"),
            "llm_backend": "mock",
            "vlm_max_cost_per_claim_usd": Decimal("0.500000"),
            "vlm_daily_budget_usd": Decimal("0.010000"),
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "DailyPg#2026"
    now = datetime.now(UTC)
    backend = f"dailypg_{suffix}"
    job_ids: list[str] = []

    spy_provider = _ScriptedVLMProvider(
        backend_name=backend,
        outcomes=["delegate_mock"],
        fixed_cost_usd=Decimal("0.002000"),
        repeat_last=True,
        settings=test_settings,
    )
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, vehiculo_2_id = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            redis_client = app.state.redis_client
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
            )

            orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=spy_provider,
                embedding_provider=app.state.embedding_provider,
                redis_client=redis_client,
            )
            app.state.vlm_orchestrator = orchestrator

            # Verifica aritmética entera en micro-dólares en Redis
            await orchestrator.budget_tracker.record_cost(
                tenant_id, uuid4(), Decimal("0.001234")
            )
            await orchestrator.budget_tracker.record_cost(
                tenant_id, uuid4(), Decimal("0.000766")
            )
            daily_key = orchestrator.budget_tracker._daily_key(tenant_id)
            assert await redis_client.get(daily_key) == "2000"

            # Vaciar Redis por completo para simular reinicio/evicción de caché
            await _cleanup_redis_keys(redis_client, tenant_ids=(tenant_id,))

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_email, "password": pw}
                    )
                ).json()["access_token"]

                # Siniestro 1 tiene dictamen previo de hoy por USD 0.010000 en PostgreSQL
                c1_id = (
                    await client.post(
                        "/v1/claims",
                        headers={"Authorization": f"Bearer {token}"},
                        json={
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=2)).isoformat(),
                            "relato_denuncia": "Siniestro previo del día UTC actual.",
                        },
                    )
                ).json()["id"]

                async with session_factory() as db_sess, db_sess.begin():
                    db_sess.add(
                        DictamenPericialIA(
                            id=uuid4(),
                            tenant_id=tenant_id,
                            siniestro_id=UUID(c1_id),
                            vlm_backend=backend,
                            vlm_model_tier=VlmModelTier.TIER_1_FLASH_V25.value,
                            vlm_model_name="gemini-3-flash-preview",
                            latency_ms=500,
                            prompt_tokens=100,
                            completion_tokens=50,
                            total_tokens=150,
                            telemetry_estimated_cost_usd=Decimal("0.010000"),
                            max_cosine_similarity=Decimal("0.0000"),
                            duplicate_detected=False,
                            raw_structured_response_json={},
                        )
                    )

                # Siniestro 2 (nuevo claim_id = $0) debe bloquearse por techo diario en PostgreSQL
                c2_id = (
                    await client.post(
                        "/v1/claims",
                        headers={"Authorization": f"Bearer {token}"},
                        json={
                            "vehiculo_id": str(vehiculo_2_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Segundo siniestro bloqueado por techo diario PG.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{c2_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                res = await client.post(
                    f"/v1/claims/{c2_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert res.status_code == 200
                body = res.json()
                assert spy_provider.calls == 0
                assert body["dictamen_id"] is None
                assert body["claim_status"] == SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
                assert body["ai_execution_telemetry"]["fallback_triggered"] is True
                assert body["ai_execution_telemetry"]["degraded_reason"] == "EXCESO_CUOTA_TOKENS"
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_pgvector_screening_timeout_degrades_to_manual_without_500(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ScreeningTimeoutError degrada a DERIVADO_PERITAJE_MANUAL sin HTTP 500 ni llamadas VLM."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_pg_timeout"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    pw = "PgTimeout#2026"
    now = datetime.now(UTC)
    backend = f"pgto_{suffix}"
    job_ids: list[str] = []

    spy_provider = _ScriptedVLMProvider(backend_name=backend, settings=test_settings)
    app = create_app(test_settings)

    try:
        taller_email, _, vehiculo_1_id, _ = await _seed_claim_actor(
            session_factory, tenant_id=tenant_id, suffix=suffix, password=pw
        )
        scene_jpeg = _encode_jpeg(_make_realistic_car_scene_rgb())

        async with app.router.lifespan_context(app):
            redis_client = app.state.redis_client
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                clear_dlq=True,
            )

            orchestrator = create_vlm_orchestrator(
                settings=test_settings,
                primary_provider=spy_provider,
                embedding_provider=app.state.embedding_provider,
                redis_client=redis_client,
            )
            app.state.vlm_orchestrator = orchestrator

            async def _raise_screening_timeout(*args, **kwargs):
                raise ScreeningTimeoutError("Timeout simulado HNSW > 500 ms")

            monkeypatch.setattr(
                "app.services.vlm.orchestrator.compute_and_screen_claim_photos",
                _raise_screening_timeout,
            )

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
                            "vehiculo_id": str(vehiculo_1_id),
                            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
                            "relato_denuncia": "Prueba degradación por timeout pgvector.",
                        },
                    )
                ).json()["id"]

                up_res = await client.post(
                    f"/v1/claims/{claim_id}/evidence/upload-pack",
                    headers={"Authorization": f"Bearer {token}"},
                    files=[("files", ("frontal.jpg", scene_jpeg, "image/jpeg"))],
                    data={"angulos": AnguloFoto.FRONTAL.value},
                )
                assert up_res.status_code == 202
                job_ids.append(up_res.json()["job_id"])

                res = await client.post(
                    f"/v1/claims/{claim_id}/analyze-damage",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert res.status_code == 200
                body = res.json()
                assert spy_provider.calls == 0
                assert body["dictamen_id"] is None
                assert body["claim_status"] == SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
                assert body["ai_execution_telemetry"]["fallback_triggered"] is True
                assert (
                    body["ai_execution_telemetry"]["degraded_reason"]
                    == "PGVECTOR_SCREENING_TIMEOUT"
                )
                assert len(orchestrator.in_memory_dlq) == 1
                assert orchestrator.in_memory_dlq[0]["reason"] == "PGVECTOR_SCREENING_TIMEOUT"
    finally:
        redis_client = getattr(app.state, "redis_client", None)
        if redis_client is not None:
            await _cleanup_redis_keys(
                redis_client,
                backends=(backend,),
                tenant_ids=(tenant_id,),
                job_ids=job_ids,
                clear_dlq=True,
            )
        await _cleanup_test_tenant(session_factory, tenant_id)
        await engine.dispose()
