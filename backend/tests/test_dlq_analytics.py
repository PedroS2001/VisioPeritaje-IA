"""Pruebas de integración para inspección multi-tenant y reproceso de cola DLQ (6.8)."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AnguloFoto,
    AuditLog,
    FotoSiniestro,
    FranquiciaTipo,
    Poliza,
    PolizaEstado,
    Siniestro,
    SiniestroEstado,
    Tenant,
    User,
    UserRole,
    Vehiculo,
)
from app.seeds.seed_data import seed_demo_data
from app.services.storage import LocalStorageAdapter
from app.services.vlm.orchestrator import DLQ_VLM_FAILED_KEY


async def _login(client: httpx.AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post("/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _make_sample_webp_bytes() -> bytes:
    img = Image.new("RGB", (640, 480), color=(42, 96, 148))
    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=85)
    return buf.getvalue()


async def _cleanup_tenant(session_factory: Any, tenant_id: UUID) -> None:
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
        for table in (
            "audit_logs",
            "liquidaciones_oficiales",
            "detecciones_pieza_ia",
            "dictamenes_periciales_ia",
            "items_presupuesto_taller",
            "presupuestos_taller",
            "fotos_siniestro",
            "siniestros",
            "fotos_inspeccion_previa",
            "vehiculos",
            "polizas",
            "catalogo_repuestos_vin",
            "baremo_cesvi",
            "users",
        ):
            await session.execute(
                text(f"DELETE FROM {table} WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        await session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


@pytest.mark.asyncio
async def test_dlq_listing_tenant_isolation_and_retry_recovery(tmp_path: Path) -> None:
    """Valida GET /v1/analytics/dlq, aislamiento cross-tenant y reproceso con AuditLog."""
    base_settings = get_settings()
    test_settings = base_settings.model_copy(
        update={
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "dlq_storage"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(test_settings)
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = create_app(settings_override=test_settings)

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    suffix = tenant_a_id.hex[:8]
    perito_a_id = uuid4()
    taller_a_id = uuid4()
    perito_b_id = uuid4()
    claim_a_id = uuid4()
    claim_b_id = uuid4()
    poliza_a_id = uuid4()
    vehiculo_a_id = uuid4()
    poliza_b_id = uuid4()
    vehiculo_b_id = uuid4()
    now = datetime.now(UTC)

    perito_a_email = f"perito-dlq-a-{suffix}@test.local"
    taller_a_email = f"taller-dlq-a-{suffix}@test.local"
    perito_b_email = f"perito-dlq-b-{suffix}@test.local"
    pw = "DlqTest2026!"
    claim_a_num = f"#DLQA-{suffix.upper()}"
    claim_b_num = f"#DLQB-{suffix.upper()}"

    webp_bytes = _make_sample_webp_bytes()
    webp_sha = sha256(webp_bytes).hexdigest()
    webp_key = f"{tenant_a_id}/{claim_a_id}/frontal_1024.webp"
    storage = LocalStorageAdapter(base_path=test_settings.local_storage_path)
    stored_webp = await storage.put_webp(webp_key, webp_bytes, content_type="image/webp")

    dlq_payload_a = json.dumps(
        {
            "dlq_id": str(uuid4()),
            "claim_id": str(claim_a_id),
            "tenant_id": str(tenant_a_id),
            "numero_siniestro": claim_a_num,
            "backend": "gemini",
            "tier": "TIER_1",
            "reason": "Circuit breaker OPEN simulado en prueba DLQ",
            "error_code": "CIRCUIT_OPEN",
            "circuit_breaker_state": "OPEN",
            "request_id": f"req-dlq-a-{suffix}",
            "sla_vencimiento_art56": (now + timedelta(days=29)).isoformat(),
            "failed_at_utc": now.isoformat(),
        }
    )
    dlq_payload_b = json.dumps(
        {
            "dlq_id": str(uuid4()),
            "claim_id": str(claim_b_id),
            "tenant_id": str(tenant_b_id),
            "numero_siniestro": claim_b_num,
            "backend": "gemini",
            "tier": "TIER_1",
            "reason": "Incidente aislado tenant B",
            "error_code": "VLM_TRANSIENT_FAILURE",
            "circuit_breaker_state": "CLOSED",
            "request_id": f"req-dlq-b-{suffix}",
            "sla_vencimiento_art56": (now + timedelta(days=29)).isoformat(),
            "failed_at_utc": now.isoformat(),
        }
    )

    try:
        pw_hash = hash_password(pw)
        async with session_factory() as session_a, session_a.begin():
            await set_tenant_context(session_a, tenant_a_id)
            session_a.add(
                Tenant(
                    id=tenant_a_id,
                    nombre="Tenant DLQ A",
                    slug=f"dlq-a-{suffix}",
                    activo=True,
                )
            )
            await session_a.flush()
            session_a.add_all(
                [
                    User(
                        id=perito_a_id,
                        tenant_id=tenant_a_id,
                        email=perito_a_email,
                        nombre_completo="Perito DLQ A",
                        rol=UserRole.PERITO_AUDITOR.value,
                        password_hash=pw_hash,
                        activo=True,
                    ),
                    User(
                        id=taller_a_id,
                        tenant_id=tenant_a_id,
                        email=taller_a_email,
                        nombre_completo="Taller DLQ A",
                        rol=UserRole.TALLER.value,
                        taller_codigo="TAL-DLQ-1",
                        password_hash=pw_hash,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_a_id,
                        tenant_id=tenant_a_id,
                        numero_poliza=f"POL-DLQA-{suffix}",
                        asegurado_nombre="Asegurado DLQ A",
                        estado=PolizaEstado.VIGENTE.value,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("20000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA.value,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=330),
                    ),
                ]
            )
            await session_a.flush()
            session_a.add(
                Vehiculo(
                    id=vehiculo_a_id,
                    tenant_id=tenant_a_id,
                    poliza_id=poliza_a_id,
                    vin=f"DA{suffix[:6].upper()}000000001",
                    patente=f"DA{suffix[:5].upper()}",
                    marca="Volkswagen",
                    modelo="Amarok",
                    anio=2025,
                )
            )
            await session_a.flush()
            session_a.add(
                Siniestro(
                    id=claim_a_id,
                    tenant_id=tenant_a_id,
                    vehiculo_id=vehiculo_a_id,
                    creado_por_user_id=taller_a_id,
                    numero_siniestro=claim_a_num,
                    estado=SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value,
                    fecha_ocurrencia=now - timedelta(days=2),
                    fecha_denuncia=now - timedelta(days=1),
                    sla_vencimiento_art56=now + timedelta(days=29),
                    relato_denuncia="Choque frontal pendiente por caída de proveedor.",
                )
            )
            await session_a.flush()
            session_a.add(
                FotoSiniestro(
                    id=uuid4(),
                    tenant_id=tenant_a_id,
                    siniestro_id=claim_a_id,
                    angulo=AnguloFoto.FRONTAL.value,
                    s3_key_raw=f"{tenant_a_id}/{claim_a_id}/raw.webp",
                    s3_key_webp_1024=stored_webp.storage_key,
                    mime_type="image/webp",
                    tamano_bytes_raw=len(webp_bytes),
                    tamano_bytes_webp=len(webp_bytes),
                    sha256_raw=webp_sha,
                    server_timestamp_utc=now,
                    varianza_laplaciano=Decimal("250.0000"),
                    brillo_medio=Decimal("98.0000"),
                    ela_score=Decimal("0.0100"),
                    validacion_forense_ok=True,
                )
            )

        async with session_factory() as session_b, session_b.begin():
            await set_tenant_context(session_b, tenant_b_id)
            session_b.add(
                Tenant(
                    id=tenant_b_id,
                    nombre="Tenant DLQ B",
                    slug=f"dlq-b-{suffix}",
                    activo=True,
                )
            )
            await session_b.flush()
            session_b.add_all(
                [
                    User(
                        id=perito_b_id,
                        tenant_id=tenant_b_id,
                        email=perito_b_email,
                        nombre_completo="Perito DLQ B",
                        rol=UserRole.PERITO_AUDITOR.value,
                        password_hash=pw_hash,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_b_id,
                        tenant_id=tenant_b_id,
                        numero_poliza=f"POL-DLQB-{suffix}",
                        asegurado_nombre="Asegurado DLQ B",
                        estado=PolizaEstado.VIGENTE.value,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("18000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA.value,
                        valor_franquicia=Decimal("90000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=330),
                    ),
                ]
            )
            await session_b.flush()
            session_b.add(
                Vehiculo(
                    id=vehiculo_b_id,
                    tenant_id=tenant_b_id,
                    poliza_id=poliza_b_id,
                    vin=f"DB{suffix[:6].upper()}000000001",
                    patente=f"DB{suffix[:5].upper()}",
                    marca="Toyota",
                    modelo="Hilux",
                    anio=2024,
                )
            )
            await session_b.flush()
            session_b.add(
                Siniestro(
                    id=claim_b_id,
                    tenant_id=tenant_b_id,
                    vehiculo_id=vehiculo_b_id,
                    creado_por_user_id=perito_b_id,
                    numero_siniestro=claim_b_num,
                    estado=SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value,
                    fecha_ocurrencia=now - timedelta(days=2),
                    fecha_denuncia=now - timedelta(days=1),
                    sla_vencimiento_art56=now + timedelta(days=29),
                    relato_denuncia="Expediente aislado de Tenant B en DLQ.",
                )
            )

        async with app.router.lifespan_context(app):
            redis_client = getattr(app.state, "redis_client", None)
            orchestrator = app.state.vlm_orchestrator
            if redis_client is not None:
                await redis_client.rpush(DLQ_VLM_FAILED_KEY, dlq_payload_a, dlq_payload_b)
            else:
                orchestrator.in_memory_dlq.append(dlq_payload_a)
                orchestrator.in_memory_dlq.append(dlq_payload_b)

            # Simular Circuit Breaker abierto para mock antes del reintento manual
            for _ in range(5):
                await orchestrator.circuit_breaker.record_failure("mock")
            assert await orchestrator.circuit_breaker.get_state("mock") == "OPEN"

            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://testserver"
                ) as client:
                    hdr_perito_a = await _login(client, perito_a_email, pw)
                    hdr_taller_a = await _login(client, taller_a_email, pw)
                    hdr_perito_b = await _login(client, perito_b_email, pw)

                    # 1. 401 sin token & 403 TALLER
                    r_unauth = await client.get("/v1/analytics/dlq")
                    assert r_unauth.status_code == 401
                    r_taller_list = await client.get("/v1/analytics/dlq", headers=hdr_taller_a)
                    assert r_taller_list.status_code == 403
                    r_taller_retry = await client.post(
                        f"/v1/analytics/dlq/{claim_a_id}/retry",
                        headers=hdr_taller_a,
                    )
                    assert r_taller_retry.status_code == 403

                    # 2. Tenant A solo lista incidentes de Tenant A (nunca Tenant B)
                    r_list_a = await client.get("/v1/analytics/dlq", headers=hdr_perito_a)
                    assert r_list_a.status_code == 200, r_list_a.text
                    body_a = r_list_a.json()
                    assert body_a["circuit_breaker_state"] == "OPEN"
                    returned_claims_a = {item["claim_id"] for item in body_a["items"]}
                    assert str(claim_a_id) in returned_claims_a
                    assert str(claim_b_id) not in returned_claims_a

                    # 3. Tenant A recibe 404 intentando reintentar siniestro de Tenant B
                    r_cross_retry = await client.post(
                        f"/v1/analytics/dlq/{claim_b_id}/retry",
                        headers=hdr_perito_a,
                    )
                    assert r_cross_retry.status_code == 404

                    # 4. Tenant A reprocesa exitosamente su siniestro en DLQ
                    r_retry_a = await client.post(
                        f"/v1/analytics/dlq/{claim_a_id}/retry",
                        headers=hdr_perito_a,
                    )
                    assert r_retry_a.status_code == 200, r_retry_a.text
                    retry_data = r_retry_a.json()
                    assert retry_data["claim_id"] == str(claim_a_id)
                    assert retry_data["fallback_triggered"] is False
                    assert retry_data["removed_dlq_entries"] >= 1
                    assert retry_data["vlm_backend"] == "mock"
                    assert (
                        retry_data["claim_status"]
                        == SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value
                    )

                    # 5. Cola DLQ de Tenant A quedó vacía para claim_a_id
                    r_after_a = await client.get("/v1/analytics/dlq", headers=hdr_perito_a)
                    assert r_after_a.status_code == 200
                    assert str(claim_a_id) not in {
                        item["claim_id"] for item in r_after_a.json()["items"]
                    }

                    # 6. Cola DLQ de Tenant B permanece intacta
                    r_after_b = await client.get("/v1/analytics/dlq", headers=hdr_perito_b)
                    assert r_after_b.status_code == 200
                    assert str(claim_b_id) in {
                        item["claim_id"] for item in r_after_b.json()["items"]
                    }

                # 7. AuditLog registrado para DLQ_VLM_RETRY
                async with session_factory() as audit_sess:
                    await set_tenant_context(audit_sess, tenant_a_id)
                    logs = (
                        (
                            await audit_sess.execute(
                                select(AuditLog).where(
                                    AuditLog.tenant_id == tenant_a_id,
                                    AuditLog.siniestro_id == claim_a_id,
                                    AuditLog.accion == "DLQ_VLM_RETRY",
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert len(logs) == 1
            finally:
                if redis_client is not None:
                    await redis_client.lrem(DLQ_VLM_FAILED_KEY, 0, dlq_payload_a)
                    await redis_client.lrem(DLQ_VLM_FAILED_KEY, 0, dlq_payload_b)
                    await orchestrator.circuit_breaker.record_success("mock")
                else:
                    orchestrator.in_memory_dlq.clear()
    finally:
        await _cleanup_tenant(session_factory, tenant_a_id)
        await _cleanup_tenant(session_factory, tenant_b_id)
        await engine.dispose()
