"""Pruebas de integración API para liquidación CESVI, AuditLog, sign-off ERP, RLS y FinOps."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AuditLog,
    DeteccionPiezaIA,
    DictamenPericialIA,
    FranquiciaTipo,
    ItemPresupuestoTaller,
    LiquidacionEstado,
    LiquidacionOficial,
    PhysicalSeverity,
    PieceCode,
    Poliza,
    PolizaEstado,
    PresupuestoTaller,
    Siniestro,
    SiniestroEstado,
    TechnicalAction,
    Tenant,
    User,
    UserRole,
    Vehiculo,
    VlmModelTier,
)
from app.seeds.seed_data import (
    CASE_1_ID,
    DEMO_TENANT_ID,
    seed_demo_data,
)


class _BrokenRedis:
    """Simula caída total de Redis para validar fallback seguro en FinOps."""

    async def get(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("Redis offline")

    async def llen(self, *_args: Any, **_kwargs: Any) -> int:
        raise RuntimeError("Redis offline")

    async def aclose(self) -> None:
        return None


def _make_test_app(settings_override: Settings | None = None) -> Any:
    cfg = settings_override or get_settings()
    return create_app(settings_override=cfg)


async def _login(client: httpx.AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post("/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _create_temp_claim_fixture(
    session_factory: Any,
    *,
    tenant_id: UUID = DEMO_TENANT_ID,
    vin_prefix: str = "8AD2C5F2",
    suma_asegurada: Decimal = Decimal("10000000.00"),
    franquicia: Decimal = Decimal("120000.00"),
    severidad: PhysicalSeverity = PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
    accion_ia: TechnicalAction = TechnicalAction.REPARAR_Y_PINTAR,
    requiere_reemplazo: bool = False,
    fraud_flag: bool = False,
    max_cosine: Decimal = Decimal("0.1000"),
    pieces_override: list[PieceCode] | None = None,
) -> UUID:
    now = datetime.now(UTC)
    suffix = uuid4().hex[:8]
    vin = f"{vin_prefix}{suffix.upper()}"
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    claim_id = uuid4()
    presup_id = uuid4()
    dictamen_id = uuid4()
    pieces = pieces_override or [PieceCode.PIEZA_GUARDABARROS_DEL_IZQ]

    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
        session.add(
            Poliza(
                id=poliza_id,
                tenant_id=tenant_id,
                numero_poliza=f"POL-T-{suffix}",
                asegurado_nombre="Asegurado Test Integración",
                estado=PolizaEstado.VIGENTE.value,
                cobertura_tipo="TODO_RIESGO",
                suma_asegurada=suma_asegurada,
                tipo_franquicia=FranquiciaTipo.FIJA.value,
                valor_franquicia=franquicia,
                vigencia_desde=now - timedelta(days=30),
                vigencia_hasta=now + timedelta(days=335),
            )
        )
        await session.flush()
        session.add(
            Vehiculo(
                id=vehiculo_id,
                tenant_id=tenant_id,
                poliza_id=poliza_id,
                vin=vin,
                patente=f"TT-{suffix[:4]}",
                marca="Peugeot",
                modelo="208",
                anio=2023,
            )
        )
        await session.flush()
        session.add(
            Siniestro(
                id=claim_id,
                tenant_id=tenant_id,
                vehiculo_id=vehiculo_id,
                numero_siniestro=f"#T-{suffix}",
                estado=SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                fecha_ocurrencia=now - timedelta(days=3),
                fecha_denuncia=now - timedelta(days=2),
                sla_vencimiento_art56=now + timedelta(days=28),
                relato_denuncia="Siniestro temporal de prueba para Fase 4.",
                flag_sospecha_fraude=fraud_flag,
            )
        )
        await session.flush()
        session.add(
            PresupuestoTaller(
                id=presup_id,
                tenant_id=tenant_id,
                siniestro_id=claim_id,
                taller_nombre="Taller Prueba API",
                numero_presupuesto=f"PRE-{suffix}",
                moneda="ARS",
                total_presupuestado=Decimal(len(pieces)) * Decimal("1500000.00"),
            )
        )
        await session.flush()
        for piece in pieces:
            session.add(
                ItemPresupuestoTaller(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    presupuesto_id=presup_id,
                    codigo_pieza=piece.value,
                    descripcion_taller=f"Trabajo sobre {piece.value}",
                    accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                    horas_chapa_cotizadas=Decimal("7.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("900000.00"),
                    costo_mano_obra_cotizado=Decimal("600000.00"),
                    subtotal_item_cotizado=Decimal("1500000.00"),
                )
            )

        session.add(
            DictamenPericialIA(
                id=dictamen_id,
                tenant_id=tenant_id,
                siniestro_id=claim_id,
                vlm_backend="mock",
                vlm_model_tier=VlmModelTier.MOCK.value,
                vlm_model_name="mock-vlm-v1",
                latency_ms=15,
                prompt_tokens=100,
                completion_tokens=50,
                total_tokens=150,
                telemetry_estimated_cost_usd=Decimal("0.000500"),
                max_cosine_similarity=max_cosine,
                duplicate_detected=fraud_flag,
            )
        )
        await session.flush()
        for piece in pieces:
            session.add(
                DeteccionPiezaIA(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    dictamen_id=dictamen_id,
                    codigo_pieza=piece.value,
                    display_name=piece.value,
                    severidad_fisica=severidad.value,
                    accion_tecnica_prescrita=accion_ia.value,
                    requiere_reemplazo=requiere_reemplazo,
                    bounding_box_normalized=[0.1, 0.1, 0.5, 0.5],
                    presente_en_inspeccion_previa=False,
                )
            )
    return claim_id


async def _cleanup_temp_claim(
    session_factory: Any,
    claim_id: UUID,
    *,
    tenant_id: UUID = DEMO_TENANT_ID,
) -> None:
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
        claim = await session.get(Siniestro, claim_id)
        if claim is not None:
            veh_id = claim.vehiculo_id
            veh = await session.get(Vehiculo, veh_id)
            pol_id = veh.poliza_id if veh is not None else None
            await session.execute(delete(AuditLog).where(AuditLog.siniestro_id == claim_id))
            await session.execute(delete(Siniestro).where(Siniestro.id == claim_id))
            if veh is not None:
                await session.execute(delete(Vehiculo).where(Vehiculo.id == veh_id))
            if pol_id is not None:
                await session.execute(delete(Poliza).where(Poliza.id == pol_id))


async def test_settlement_calculate_adjust_signoff_auditlog_and_double_signoff_409() -> None:
    """Flujo E2E real: #2026-088412 + ciclo completo con AuditLog y bloqueo doble sign-off."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()
    temp_claim_id: UUID | None = None

    try:
        temp_claim_id = await _create_temp_claim_fixture(session_factory)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")

                # 1. Validar caso canónico #2026-088412 sin aprobarlo para preservar estado demo
                r_canon = await client.post(
                    f"/v1/claims/{CASE_1_ID}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_canon.status_code == 200, r_canon.text
                canon = r_canon.json()
                assert canon["total_presupuesto_taller"] == "1420000.00"
                assert canon["total_baremo_cesvi"] == "340000.00"
                assert canon["ahorro_sobreprecio_detectado"] == "1080000.00"
                assert canon["monto_franquicia_aplicada"] == "120000.00"
                assert canon["monto_a_indemnizar_neto"] == "220000.00"

                # 2. Ciclo completo sobre claim temporal: calculate -> adjust -> sign-off
                r_calc = await client.post(
                    f"/v1/claims/{temp_claim_id}/settlement/calculate",
                    headers={**hdr_perito, "X-Request-ID": "req-calc-f4"},
                )
                assert r_calc.status_code == 200, r_calc.text
                assert r_calc.json()["total_baremo_cesvi"] == "250000.00"
                assert r_calc.json()["monto_a_indemnizar_neto"] == "130000.00"

                r_adj = await client.patch(
                    f"/v1/claims/{temp_claim_id}/settlement/adjust",
                    headers={**hdr_perito, "X-Request-ID": "req-adj-f4"},
                    json={
                        "motivo": "Ajuste por hora adicional de desarmado de pasarruedas",
                        "ajustes": [
                            {
                                "codigo_pieza": "PIEZA_GUARDABARROS_DEL_IZQ",
                                "horas_chapa_baremo": "5.00",
                                "panos_pintura_baremo": "1.00",
                            }
                        ],
                    },
                )
                assert r_adj.status_code == 200, r_adj.text
                adj_body = r_adj.json()
                assert adj_body["total_baremo_cesvi"] == "290000.00"
                assert adj_body["monto_a_indemnizar_neto"] == "170000.00"
                assert adj_body["desglose_auditoria"][0]["ajuste_manual_aplicado"] is True

                r_so = await client.post(
                    f"/v1/claims/{temp_claim_id}/sign-off",
                    headers={**hdr_perito, "X-Request-ID": "req-so-f4"},
                    json={
                        "decision": "APROBAR",
                        "motivo": "Conformidad pericial completa",
                        "codigo_taller_asignado": "TAL-CABA-01",
                    },
                )
                assert r_so.status_code == 200, r_so.text
                so_body = r_so.json()
                assert so_body["estado_siniestro"] == "LIQUIDADO_OFICIAL"
                assert so_body["estado_liquidacion"] == "APROBADA_OFICIAL"
                assert so_body["erp_payload_json"]["tipo_orden"] == "ORDEN_REPARACION_Y_PAGO"
                assert so_body["erp_payload_json"]["monto_a_indemnizar_neto"] == "170000.00"

                # Verificar integridad SHA-256 del payload ERP
                erp_copy = dict(so_body["erp_payload_json"])
                digest = erp_copy.pop("sha256_integrity")
                expected_hash = hashlib.sha256(
                    json.dumps(erp_copy, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                assert digest == expected_hash

                # 3. Protección contra doble sign-off / re-ajuste / recálculo (HTTP 409)
                r_so_dup = await client.post(
                    f"/v1/claims/{temp_claim_id}/sign-off",
                    headers=hdr_perito,
                    json={"decision": "APROBAR"},
                )
                assert r_so_dup.status_code == 409

                r_adj_dup = await client.patch(
                    f"/v1/claims/{temp_claim_id}/settlement/adjust",
                    headers=hdr_perito,
                    json={
                        "motivo": "Intento inválido post cierre",
                        "ajustes": [
                            {
                                "codigo_pieza": "PIEZA_GUARDABARROS_DEL_IZQ",
                                "horas_chapa_baremo": "1.00",
                            }
                        ],
                    },
                )
                assert r_adj_dup.status_code == 409

                r_calc_dup = await client.post(
                    f"/v1/claims/{temp_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_calc_dup.status_code == 409

        # 4. Verificar filas inmutables en audit_logs
        async with session_factory() as check_session:
            await set_tenant_context(check_session, DEMO_TENANT_ID)
            logs = (
                await check_session.execute(
                    select(AuditLog)
                    .where(AuditLog.siniestro_id == temp_claim_id)
                    .order_by(AuditLog.created_at.asc())
                )
            ).scalars().all()
            assert [row.accion for row in logs] == [
                "SETTLEMENT_CALCULATE",
                "SETTLEMENT_MANUAL_ADJUST",
                "SETTLEMENT_SIGN_OFF",
            ]
            assert logs[1].request_id == "req-adj-f4"
            assert logs[1].valores_anteriores_json is not None
            assert logs[1].valores_anteriores_json["total_baremo_cesvi"] == "250000.00"
            assert logs[1].valores_nuevos_json is not None
            assert logs[1].valores_nuevos_json["total_baremo_cesvi"] == "290000.00"
            assert logs[2].request_id == "req-so-f4"
            assert logs[2].valores_nuevos_json["erp_tipo_orden"] == "ORDEN_REPARACION_Y_PAGO"
    finally:
        if temp_claim_id is not None:
            await _cleanup_temp_claim(session_factory, temp_claim_id)
        async with session_factory() as clean_session, clean_session.begin():
            await set_tenant_context(clean_session, DEMO_TENANT_ID)
            await clean_session.execute(
                delete(AuditLog).where(AuditLog.siniestro_id == CASE_1_ID)
            )
        await engine.dispose()


async def test_signoff_exc03_antifraud_and_exc07_total_loss_rules() -> None:
    """Valida reglas EXC-03 (solo GERENTE_ANTIFRAUDE rechaza) y EXC-07 (DT >= 80%)."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()
    fraud_claim_id: UUID | None = None
    dt_claim_id: UUID | None = None
    normal_claim_id: UUID | None = None

    try:
        fraud_claim_id = await _create_temp_claim_fixture(
            session_factory,
            fraud_flag=True,
            max_cosine=Decimal("0.9200"),
        )
        dt_claim_id = await _create_temp_claim_fixture(
            session_factory,
            vin_prefix="8AP359A2",
            suma_asegurada=Decimal("10000000.00"),
            severidad=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
            accion_ia=TechnicalAction.REEMPLAZAR,
            requiere_reemplazo=True,
            pieces_override=[
                PieceCode.PIEZA_CAPOT,
                PieceCode.PIEZA_PARAGOLPES_DEL,
                PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                PieceCode.PIEZA_GUARDABARROS_DEL_DER,
                PieceCode.PIEZA_OPTICA_DEL_IZQ,
                PieceCode.PIEZA_OPTICA_DEL_DER,
                PieceCode.PIEZA_PUERTA_DEL_IZQ,
            ],
        )
        normal_claim_id = await _create_temp_claim_fixture(session_factory)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")
                hdr_fraude = await _login(client, "fraude@visioperitaje.ar", "Fraude2026!")

                # EXC-03 Fraude
                r_fc = await client.post(
                    f"/v1/claims/{fraud_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_fc.status_code == 200
                assert r_fc.json()["bloqueada_por_fraude"] is True

                r_f_approve = await client.post(
                    f"/v1/claims/{fraud_claim_id}/sign-off",
                    headers=hdr_fraude,
                    json={"decision": "APROBAR"},
                )
                assert r_f_approve.status_code == 409

                r_f_perito = await client.post(
                    f"/v1/claims/{fraud_claim_id}/sign-off",
                    headers=hdr_perito,
                    json={"decision": "RECHAZAR", "motivo": "Intento perito sin rol antifraude"},
                )
                assert r_f_perito.status_code == 403

                r_f_reject = await client.post(
                    f"/v1/claims/{fraud_claim_id}/sign-off",
                    headers=hdr_fraude,
                    json={"decision": "RECHAZAR", "motivo": "Confirmado fraude EXC-03 pgvector"},
                )
                assert r_f_reject.status_code == 200, r_f_reject.text
                assert r_f_reject.json()["estado_siniestro"] == "RECHAZADO"
                assert r_f_reject.json()["erp_payload_json"]["tipo_orden"] == "CIERRE_RECHAZO"
                assert r_f_reject.json()["erp_payload_json"]["monto_a_indemnizar_neto"] == "0.00"

                # EXC-07 Destrucción Total
                r_dc = await client.post(
                    f"/v1/claims/{dt_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_dc.status_code == 200
                assert r_dc.json()["es_destruccion_total"] is True

                r_d_approve = await client.post(
                    f"/v1/claims/{dt_claim_id}/sign-off",
                    headers=hdr_perito,
                    json={"decision": "APROBAR"},
                )
                assert r_d_approve.status_code == 409

                r_d_confirm = await client.post(
                    f"/v1/claims/{dt_claim_id}/sign-off",
                    headers=hdr_perito,
                    json={
                        "decision": "CONFIRMAR_DESTRUCCION_TOTAL",
                        "motivo": "Baja definitiva por superar 80% de suma asegurada",
                    },
                )
                assert r_d_confirm.status_code == 200, r_d_confirm.text
                assert r_d_confirm.json()["estado_siniestro"] == "DESTRUCCION_TOTAL"
                assert r_d_confirm.json()["estado_liquidacion"] == "APROBADA_OFICIAL"
                assert (
                    r_d_confirm.json()["erp_payload_json"]["tipo_orden"]
                    == "INDEMNIZACION_DESTRUCCION_TOTAL"
                )
                assert (
                    r_d_confirm.json()["erp_payload_json"]["monto_a_indemnizar_neto"]
                    == "10000000.00"
                )

                # Caso parcial normal rechaza CONFIRMAR_DESTRUCCION_TOTAL (422)
                r_nc = await client.post(
                    f"/v1/claims/{normal_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_nc.status_code == 200
                r_n_dt = await client.post(
                    f"/v1/claims/{normal_claim_id}/sign-off",
                    headers=hdr_perito,
                    json={"decision": "CONFIRMAR_DESTRUCCION_TOTAL"},
                )
                assert r_n_dt.status_code == 422
    finally:
        for cid in (fraud_claim_id, dt_claim_id, normal_claim_id):
            if cid is not None:
                await _cleanup_temp_claim(session_factory, cid)
        await engine.dispose()


async def test_rbac_taller_forbidden_and_rls_multi_tenant_isolation_under_nosuperuser() -> None:
    """Valida RBAC 403 para TALLER y aislamiento RLS estricto entre Tenant A y B sin superuser."""
    base_settings = get_settings()
    admin_engine = create_db_engine(base_settings)
    admin_factory = create_session_factory(admin_engine)
    await seed_demo_data(admin_factory)

    suffix = uuid4().hex[:8]
    role_name = f"visio_rls_f4_{suffix}"
    role_password = f"RlsF4_{suffix}!"
    db_url = make_url(base_settings.async_database_url)
    rls_url = db_url.set(username=role_name, password=role_password).render_as_string(
        hide_password=False
    )
    rls_settings = Settings(
        app_env="test",
        database_url=rls_url,
        redis_url=base_settings.redis_url,
        jwt_secret_key=base_settings.jwt_secret_key,
    )

    tenant_b_id = uuid4()
    user_b_id = uuid4()
    email_b = f"perito-b-{suffix}@tenantb.ar"
    pw_b = "PeritoB2026!"

    try:
        async with admin_factory() as setup_session, setup_session.begin():
            await setup_session.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                        CREATE ROLE {role_name}
                            LOGIN PASSWORD '{role_password}' NOSUPERUSER NOBYPASSRLS;
                    END
                    $$;
                    """
                )
            )
            await setup_session.execute(text(f"GRANT USAGE ON SCHEMA public TO {role_name}"))
            await setup_session.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                    f"TO {role_name}"
                )
            )
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_b_id,
                        slug=f"tenant-b-{suffix}",
                        nombre="Aseguradora B SA",
                        activo=True,
                    ),
                    User(
                        id=user_b_id,
                        tenant_id=tenant_b_id,
                        email=email_b,
                        password_hash=hash_password(pw_b),
                        nombre_completo="Perito Tenant B",
                        rol=UserRole.PERITO_AUDITOR.value,
                        activo=True,
                    ),
                ]
            )

        app = _make_test_app(rls_settings)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_taller = await _login(client, "taller@redhomologada.ar", "Taller2026!")
                hdr_b = await _login(client, email_b, pw_b)

                # TALLER recibe 403 en las 4 rutas nuevas de Fase 4
                assert (
                    await client.post(
                        f"/v1/claims/{CASE_1_ID}/settlement/calculate",
                        headers=hdr_taller,
                    )
                ).status_code == 403
                assert (
                    await client.patch(
                        f"/v1/claims/{CASE_1_ID}/settlement/adjust",
                        headers=hdr_taller,
                        json={
                            "motivo": "Intento taller",
                            "ajustes": [
                                {
                                    "codigo_pieza": "PIEZA_PARAGOLPES_DEL",
                                    "horas_chapa_baremo": "1.00",
                                }
                            ],
                        },
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        f"/v1/claims/{CASE_1_ID}/sign-off",
                        headers=hdr_taller,
                        json={"decision": "APROBAR"},
                    )
                ).status_code == 403
                assert (
                    await client.get("/v1/analytics/finops", headers=hdr_taller)
                ).status_code == 403

                # Tenant B no ve siniestros de Tenant A (404) ni sus métricas FinOps
                assert (
                    await client.post(
                        f"/v1/claims/{CASE_1_ID}/settlement/calculate",
                        headers=hdr_b,
                    )
                ).status_code == 404

                r_fin_b = await client.get("/v1/analytics/finops", headers=hdr_b)
                assert r_fin_b.status_code == 200, r_fin_b.text
                fin_b = r_fin_b.json()
                assert fin_b["total_claims"] == 0
                assert fin_b["ai_analyses_count"] == 0
                assert fin_b["total_ahorro_sobreprecio_ars"] == "0.00"
    finally:
        async with admin_factory() as cleanup_session, cleanup_session.begin():
            await set_tenant_context(cleanup_session, tenant_b_id)
            await cleanup_session.execute(delete(User).where(User.id == user_b_id))
            await cleanup_session.execute(delete(Tenant).where(Tenant.id == tenant_b_id))
            await cleanup_session.execute(
                text(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {role_name}")
            )
            await cleanup_session.execute(
                text(f"REVOKE USAGE ON SCHEMA public FROM {role_name}")
            )
            await cleanup_session.execute(text(f"DROP ROLE IF EXISTS {role_name}"))
        await admin_engine.dispose()


async def test_finops_analytics_metrics_and_redis_offline_fallback() -> None:
    """Valida métricas Decimal de GET /v1/analytics/finops y resiliencia ante caída Redis."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()

    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")

                r_ok = await client.get("/v1/analytics/finops", headers=hdr_perito)
                assert r_ok.status_code == 200, r_ok.text
                data = r_ok.json()
                assert data["total_claims"] >= 4
                assert Decimal(data["total_ahorro_sobreprecio_ars"]) >= Decimal("3385000.00")
                assert Decimal(data["total_baremo_cesvi_ars"]) >= Decimal("9615000.00")
                assert Decimal(data["max_cosine_similarity_observed"]) >= Decimal("0.9600")
                assert data["fraud_alerts_count"] >= 1
                assert data["exif_alerts_count"] >= 1
                assert data["total_loss_claims_count"] >= 1
                assert len(data["tier_breakdown"]) >= 1
                assert "VERDE" in data["sla_art56_summary"]

                # Simular Redis caído en app.state + DLQ de otro tenant (aislamiento cross-tenant)
                original_redis = app.state.redis_client
                app.state.redis_client = _BrokenRedis()
                other_tenant_dlq = {
                    "dlq_id": str(uuid4()),
                    "tenant_id": str(uuid4()),
                    "claim_id": str(uuid4()),
                }
                app.state.vlm_orchestrator.in_memory_dlq.append(other_tenant_dlq)
                try:
                    r_fallback = await client.get("/v1/analytics/finops", headers=hdr_perito)
                    assert r_fallback.status_code == 200, r_fallback.text
                    fb = r_fallback.json()
                    assert fb["circuit_breaker_state"] in ("CLOSED", "OPEN")
                    assert fb["dlq_vlm_failed_count"] == 0
                finally:
                    app.state.vlm_orchestrator.in_memory_dlq.pop()
                    app.state.redis_client = original_redis
    finally:
        await engine.dispose()


async def test_redteam_hardening_adjust_infinity_hydration_pii_and_concurrent_signoff() -> None:
    """Regresión Red Team: 422 en Infinity, hidratación seed, mask_pii, SLA DT y concurrencia."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()
    temp_claim_id: UUID | None = None
    dt_claim_id: UUID | None = None

    try:
        temp_claim_id = await _create_temp_claim_fixture(session_factory)
        # Insertar una liquidación resumida (estilo seed) para probar hidratación en adjust
        async with session_factory() as s, s.begin():
            await set_tenant_context(s, DEMO_TENANT_ID)
            dict_id = (
                await s.execute(
                    select(DictamenPericialIA.id).where(
                        DictamenPericialIA.siniestro_id == temp_claim_id
                    )
                )
            ).scalar_one()
            pres_id = (
                await s.execute(
                    select(PresupuestoTaller.id).where(
                        PresupuestoTaller.siniestro_id == temp_claim_id
                    )
                )
            ).scalar_one()
            s.add(
                LiquidacionOficial(
                    id=uuid4(),
                    tenant_id=DEMO_TENANT_ID,
                    siniestro_id=temp_claim_id,
                    dictamen_ia_id=dict_id,
                    presupuesto_taller_id=pres_id,
                    estado=LiquidacionEstado.PENDIENTE_SIGN_OFF.value,
                    total_presupuesto_taller=Decimal("1500000.00"),
                    total_baremo_cesvi=Decimal("250000.00"),
                    ahorro_sobreprecio_detectado=Decimal("1250000.00"),
                    monto_franquicia_aplicada=Decimal("120000.00"),
                    monto_a_indemnizar_neto=Decimal("130000.00"),
                    suma_asegurada_referencia=Decimal("10000000.00"),
                    ratio_destruccion_total_pct=Decimal("2.50"),
                    es_destruccion_total=False,
                    bloqueada_por_fraude=False,
                    desglose_auditoria_json=[
                        {
                            "codigo_pieza": PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                            "status": "OBJECION_AUTOMATICA_BAREMO",
                            "cotizado_ars": "1500000.00",
                            "homologado_ars": "250000.00",
                        }
                    ],
                )
            )

        dt_claim_id = await _create_temp_claim_fixture(
            session_factory,
            vin_prefix="8AP359A2",
            suma_asegurada=Decimal("10000000.00"),
            severidad=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
            accion_ia=TechnicalAction.REEMPLAZAR,
            requiere_reemplazo=True,
            pieces_override=[
                PieceCode.PIEZA_CAPOT,
                PieceCode.PIEZA_PARAGOLPES_DEL,
                PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                PieceCode.PIEZA_GUARDABARROS_DEL_DER,
                PieceCode.PIEZA_OPTICA_DEL_IZQ,
                PieceCode.PIEZA_OPTICA_DEL_DER,
                PieceCode.PIEZA_PUERTA_DEL_IZQ,
            ],
        )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")

                # 1. Infinity -> HTTP 422 (no 500)
                r_inf = await client.patch(
                    f"/v1/claims/{temp_claim_id}/settlement/adjust",
                    headers=hdr_perito,
                    json={
                        "motivo": "Intento de inyección Infinity",
                        "ajustes": [
                            {
                                "codigo_pieza": "PIEZA_GUARDABARROS_DEL_IZQ",
                                "costo_repuesto_oem_ars": "Infinity",
                            }
                        ],
                    },
                )
                assert r_inf.status_code == 422, r_inf.text

                # 2. Ajuste sobre liquidación resumida hidrata panos_pintura_baremo=1.00 ($290.000)
                r_adj = await client.patch(
                    f"/v1/claims/{temp_claim_id}/settlement/adjust",
                    headers=hdr_perito,
                    json={
                        "motivo": "Ajuste DNI 30111222 contacto cliente@ejemplo.com",
                        "ajustes": [
                            {
                                "codigo_pieza": "PIEZA_GUARDABARROS_DEL_IZQ",
                                "horas_chapa_baremo": "5.00",
                            }
                        ],
                    },
                )
                assert r_adj.status_code == 200, r_adj.text
                assert r_adj.json()["total_baremo_cesvi"] == "290000.00"
                assert r_adj.json()["desglose_auditoria"][0]["panos_pintura_baremo"] == "1.00"

                # 3. Sign-off concurrente (SELECT ... FOR UPDATE): solo uno 200, el otro 409
                r_a, r_b = await asyncio.gather(
                    client.post(
                        f"/v1/claims/{temp_claim_id}/sign-off",
                        headers=hdr_perito,
                        json={
                            "decision": "APROBAR",
                            "motivo": "Contacto asegurado +54 9 11 5555-4444",
                        },
                    ),
                    client.post(
                        f"/v1/claims/{temp_claim_id}/sign-off",
                        headers=hdr_perito,
                        json={
                            "decision": "APROBAR",
                            "motivo": "Segundo intento paralelo",
                        },
                    ),
                )
                statuses = sorted([r_a.status_code, r_b.status_code])
                assert statuses == [200, 409], (r_a.text, r_b.text)
                winner = r_a if r_a.status_code == 200 else r_b
                if winner.json()["erp_payload_json"]["motivo"]:
                    assert "5555-4444" not in winner.json()["erp_payload_json"]["motivo"]

                # 4. DT confirmada sale de sla_urgent_claims en /analytics/finops
                assert (
                    await client.post(
                        f"/v1/claims/{dt_claim_id}/settlement/calculate",
                        headers=hdr_perito,
                    )
                ).status_code == 200
                r_dt_before = await client.get("/v1/analytics/finops", headers=hdr_perito)
                assert any(
                    item["claim_id"] == str(dt_claim_id)
                    for item in r_dt_before.json()["sla_urgent_claims"]
                )
                assert (
                    await client.post(
                        f"/v1/claims/{dt_claim_id}/sign-off",
                        headers=hdr_perito,
                        json={"decision": "CONFIRMAR_DESTRUCCION_TOTAL"},
                    )
                ).status_code == 200
                r_dt_after = await client.get("/v1/analytics/finops", headers=hdr_perito)
                assert all(
                    item["claim_id"] != str(dt_claim_id)
                    for item in r_dt_after.json()["sla_urgent_claims"]
                )
    finally:
        for cid in (temp_claim_id, dt_claim_id):
            if cid is not None:
                await _cleanup_temp_claim(session_factory, cid)
        await engine.dispose()


async def test_antifraud_exc03_false_positive_clear_rbac_recalculate_and_approve() -> None:
    """Valida absolución auditada EXC-03 por GERENTE_ANTIFRAUDE, 403/422/409 y aprobación."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()
    fraud_claim_id: UUID | None = None
    normal_claim_id: UUID | None = None

    try:
        fraud_claim_id = await _create_temp_claim_fixture(
            session_factory,
            fraud_flag=True,
            max_cosine=Decimal("0.9600"),
        )
        normal_claim_id = await _create_temp_claim_fixture(
            session_factory,
            fraud_flag=False,
            max_cosine=Decimal("0.1200"),
        )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_taller = await _login(client, "taller@redhomologada.ar", "Taller2026!")
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")
                hdr_fraude = await _login(client, "fraude@visioperitaje.ar", "Fraude2026!")

                # Calcular liquidación inicial -> queda bloqueada por EXC-03
                calc_res = await client.post(
                    f"/v1/claims/{fraud_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert calc_res.status_code == 200
                assert calc_res.json()["bloqueada_por_fraude"] is True

                clear_payload = {
                    "motivo": (
                        "Verificada flota corporativa del mismo titular; "
                        "coincidencia visual corresponde a unidad distinta."
                    )
                }

                # TALLER y PERITO_AUDITOR reciben 403
                for denied_hdr in (hdr_taller, hdr_perito):
                    r_denied = await client.post(
                        f"/v1/claims/{fraud_claim_id}/fraud/clear",
                        headers=denied_hdr,
                        json=clear_payload,
                    )
                    assert r_denied.status_code == 403

                # Motivo < 20 chars -> 422
                r_short = await client.post(
                    f"/v1/claims/{fraud_claim_id}/fraud/clear",
                    headers=hdr_fraude,
                    json={"motivo": "Falso positivo"},
                )
                assert r_short.status_code == 422

                # Caso sin bloqueo antifraude -> 409
                r_no_fraud = await client.post(
                    f"/v1/claims/{normal_claim_id}/fraud/clear",
                    headers=hdr_fraude,
                    json=clear_payload,
                )
                assert r_no_fraud.status_code == 409

                # GERENTE_ANTIFRAUDE absuelve el falso positivo -> 200 y recalcula CESVI
                r_clear = await client.post(
                    f"/v1/claims/{fraud_claim_id}/fraud/clear",
                    headers=hdr_fraude,
                    json=clear_payload,
                )
                assert r_clear.status_code == 200, r_clear.text
                cleared_body = r_clear.json()
                assert cleared_body["bloqueada_por_fraude"] is False
                assert cleared_body["estado_liquidacion"] == "PENDIENTE_SIGN_OFF"
                assert cleared_body["estado_siniestro"] == "PENDIENTE_AUDITORIA_HUMANA"
                assert cleared_body["total_baremo_cesvi"] == "250000.00"
                assert cleared_body["audit_log_id"] is not None

                # Detalle conserva evidencia histórica pero marca fraude_desestimado=True
                r_detail = await client.get(
                    f"/v1/claims/{fraud_claim_id}",
                    headers=hdr_perito,
                )
                assert r_detail.status_code == 200
                detail = r_detail.json()
                assert detail["flag_sospecha_fraude"] is False
                assert detail["fraude_desestimado"] is True
                assert detail["dictamenes_ia"][0]["max_cosine_similarity"] == "0.9600"
                assert detail["dictamenes_ia"][0]["duplicate_detected"] is True

                # Recalcular nuevamente no vuelve a bloquear el expediente
                r_recalc = await client.post(
                    f"/v1/claims/{fraud_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_recalc.status_code == 200
                assert r_recalc.json()["bloqueada_por_fraude"] is False

                # PERITO_AUDITOR puede aprobar normalmente el expediente absuelto
                r_signoff = await client.post(
                    f"/v1/claims/{fraud_claim_id}/sign-off",
                    headers=hdr_perito,
                    json={"decision": "APROBAR", "motivo": "Aprobado tras absolución antifraude"},
                )
                assert r_signoff.status_code == 200
                assert r_signoff.json()["estado_liquidacion"] == "APROBADA_OFICIAL"
                assert r_signoff.json()["estado_siniestro"] == "LIQUIDADO_OFICIAL"
    finally:
        for cid in (fraud_claim_id, normal_claim_id):
            if cid is not None:
                await _cleanup_temp_claim(session_factory, cid)
        await engine.dispose()


async def test_claim_audit_logs_endpoint_timeline_rbac_and_rls() -> None:
    """Valida GET /v1/claims/{id}/audit-logs: orden cronológico, RBAC 401/403 y RLS 404."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()
    temp_claim_id: UUID | None = None
    tenant_b_id = uuid4()
    perito_b_email = f"perito-audit-b-{tenant_b_id.hex[:8]}@visioperitaje.ar"
    pw_b = "AuditTenantB#2026"

    try:
        temp_claim_id = await _create_temp_claim_fixture(session_factory)
        async with session_factory() as setup_b, setup_b.begin():
            await set_tenant_context(setup_b, tenant_b_id)
            setup_b.add_all(
                [
                    Tenant(
                        id=tenant_b_id,
                        slug=f"audit-b-{tenant_b_id.hex[:8]}",
                        nombre="Aseguradora Audit B",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_b_id,
                        email=perito_b_email,
                        password_hash=hash_password(pw_b),
                        nombre_completo="Perito Audit B",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 401 sin token
                r_anon = await client.get(f"/v1/claims/{temp_claim_id}/audit-logs")
                assert r_anon.status_code == 401

                hdr_taller = await _login(client, "taller@redhomologada.ar", "Taller2026!")
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")
                hdr_fraude = await _login(client, "fraude@visioperitaje.ar", "Fraude2026!")
                hdr_perito_b = await _login(client, perito_b_email, pw_b)

                # 403 para TALLER
                r_taller = await client.get(
                    f"/v1/claims/{temp_claim_id}/audit-logs",
                    headers=hdr_taller,
                )
                assert r_taller.status_code == 403

                # 404 aislamiento cross-tenant RLS
                r_cross = await client.get(
                    f"/v1/claims/{temp_claim_id}/audit-logs",
                    headers=hdr_perito_b,
                )
                assert r_cross.status_code == 404

                # Secuencia calculate -> adjust -> sign-off
                assert (
                    await client.post(
                        f"/v1/claims/{temp_claim_id}/settlement/calculate",
                        headers=hdr_perito,
                    )
                ).status_code == 200
                assert (
                    await client.patch(
                        f"/v1/claims/{temp_claim_id}/settlement/adjust",
                        headers=hdr_perito,
                        json={
                            "motivo": "Ajuste por verificación física de chapa",
                            "ajustes": [
                                {
                                    "codigo_pieza": "PIEZA_GUARDABARROS_DEL_IZQ",
                                    "horas_chapa_baremo": "5.00",
                                }
                            ],
                        },
                    )
                ).status_code == 200
                assert (
                    await client.post(
                        f"/v1/claims/{temp_claim_id}/sign-off",
                        headers=hdr_perito,
                        json={"decision": "APROBAR", "motivo": "Cierre auditado OK"},
                    )
                ).status_code == 200

                # GERENTE_ANTIFRAUDE y PERITO_AUDITOR reciben los 3 eventos en orden descendente
                r_logs = await client.get(
                    f"/v1/claims/{temp_claim_id}/audit-logs",
                    headers=hdr_fraude,
                )
                assert r_logs.status_code == 200, r_logs.text
                body = r_logs.json()
                assert body["siniestro_id"] == str(temp_claim_id)
                assert body["total"] == 3
                actions = [item["accion"] for item in body["items"]]
                assert actions == [
                    "SETTLEMENT_SIGN_OFF",
                    "SETTLEMENT_MANUAL_ADJUST",
                    "SETTLEMENT_CALCULATE",
                ]
                for item in body["items"]:
                    assert item["user_email"] == "perito@visioperitaje.ar"
                    assert item["user_rol"] == "PERITO_AUDITOR"
                    assert item["user_nombre"]
                    assert item["valores_nuevos_json"] is not None
                assert body["items"][0]["valores_anteriores_json"] is not None
                assert body["items"][1]["valores_anteriores_json"] is not None
    finally:
        if temp_claim_id is not None:
            await _cleanup_temp_claim(session_factory, temp_claim_id)
        async with session_factory() as clean_b, clean_b.begin():
            await set_tenant_context(clean_b, tenant_b_id)
            await clean_b.execute(
                text("DELETE FROM users WHERE tenant_id = :tid"), {"tid": tenant_b_id}
            )
            await clean_b.execute(
                text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_b_id}
            )
        await engine.dispose()


async def test_antifraud_exc03_confirm_fraud_reject_rbac_zero_reserve_and_audit_log() -> None:
    """Valida POST /v1/claims/{id}/fraud/reject: RBAC 403, 422, 409, reserva $0 y AuditLog."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = _make_test_app()
    fraud_claim_id: UUID | None = None
    normal_claim_id: UUID | None = None

    try:
        fraud_claim_id = await _create_temp_claim_fixture(
            session_factory,
            fraud_flag=True,
            max_cosine=Decimal("0.9600"),
        )
        normal_claim_id = await _create_temp_claim_fixture(
            session_factory,
            fraud_flag=False,
            max_cosine=Decimal("0.1200"),
        )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_taller = await _login(client, "taller@redhomologada.ar", "Taller2026!")
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")
                hdr_fraude = await _login(client, "fraude@visioperitaje.ar", "Fraude2026!")

                # Calcular liquidación inicial -> queda bloqueada por EXC-03
                calc_res = await client.post(
                    f"/v1/claims/{fraud_claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert calc_res.status_code == 200
                assert calc_res.json()["bloqueada_por_fraude"] is True

                reject_payload = {
                    "motivo": (
                        "Confirmada reutilización dolosa de fotografías de siniestro anterior "
                        "sobre distinta unidad."
                    )
                }

                # TALLER y PERITO_AUDITOR reciben 403
                for denied_hdr in (hdr_taller, hdr_perito):
                    r_denied = await client.post(
                        f"/v1/claims/{fraud_claim_id}/fraud/reject",
                        headers=denied_hdr,
                        json=reject_payload,
                    )
                    assert r_denied.status_code == 403

                # Motivo < 20 chars -> 422
                r_short = await client.post(
                    f"/v1/claims/{fraud_claim_id}/fraud/reject",
                    headers=hdr_fraude,
                    json={"motivo": "Fraude confirmado"},
                )
                assert r_short.status_code == 422

                # Caso sin bloqueo antifraude -> 409
                r_no_fraud = await client.post(
                    f"/v1/claims/{normal_claim_id}/fraud/reject",
                    headers=hdr_fraude,
                    json=reject_payload,
                )
                assert r_no_fraud.status_code == 409

                # GERENTE_ANTIFRAUDE confirma fraude y rechaza -> 200 y reserva/neto $0.00
                r_reject = await client.post(
                    f"/v1/claims/{fraud_claim_id}/fraud/reject",
                    headers=hdr_fraude,
                    json=reject_payload,
                )
                assert r_reject.status_code == 200, r_reject.text
                body = r_reject.json()
                assert body["estado_siniestro"] == "RECHAZADO"
                assert body["estado_liquidacion"] == "RECHAZADA"
                assert body["monto_a_indemnizar_neto"] == "0.00"
                assert body["bloqueada_por_fraude"] is True
                assert body["audit_log_id"] is not None

                # Persistencia ACID en BD: reserva $0.00, ERP CIERRE_RECHAZO y AuditLog
                async with session_factory() as check_session:
                    await set_tenant_context(check_session, DEMO_TENANT_ID)
                    siniestro_db = (
                        await check_session.execute(
                            select(Siniestro).where(Siniestro.id == fraud_claim_id)
                        )
                    ).scalar_one()
                    assert siniestro_db.estado == SiniestroEstado.RECHAZADO.value
                    assert siniestro_db.reserva_economica_acid == Decimal("0.00")

                    liq_db = (
                        await check_session.execute(
                            select(LiquidacionOficial).where(
                                LiquidacionOficial.siniestro_id == fraud_claim_id
                            )
                        )
                    ).scalar_one()
                    assert liq_db.estado == LiquidacionEstado.RECHAZADA.value
                    assert liq_db.erp_payload_json is not None
                    assert liq_db.erp_payload_json["tipo_orden"] == "CIERRE_RECHAZO"
                    assert liq_db.erp_payload_json["monto_a_indemnizar_neto"] == "0.00"

                    audit_db = (
                        await check_session.execute(
                            select(AuditLog).where(AuditLog.id == UUID(body["audit_log_id"]))
                        )
                    ).scalar_one()
                    assert audit_db.accion == "FRAUD_CONFIRMED_REJECTED"

                # No puede volver a rechazarse ni absolverse una vez cerrado en RECHAZADO -> 409
                assert (
                    await client.post(
                        f"/v1/claims/{fraud_claim_id}/fraud/reject",
                        headers=hdr_fraude,
                        json=reject_payload,
                    )
                ).status_code == 409
                assert (
                    await client.post(
                        f"/v1/claims/{fraud_claim_id}/fraud/clear",
                        headers=hdr_fraude,
                        json=reject_payload,
                    )
                ).status_code == 409
    finally:
        for cid in (fraud_claim_id, normal_claim_id):
            if cid is not None:
                await _cleanup_temp_claim(session_factory, cid)
        await engine.dispose()
