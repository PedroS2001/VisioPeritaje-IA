"""Pruebas de integración para ampliaciones de presupuesto (6.5), RBAC, AuditLog y recálculo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AuditLog,
    BaremoCesvi,
    CatalogoRepuestosVin,
    DeteccionPiezaIA,
    DictamenPericialIA,
    FranquiciaTipo,
    ItemPresupuestoTaller,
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
from app.seeds.seed_data import seed_demo_data


async def _login(client: httpx.AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post("/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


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


async def test_budget_supplement_rbac_audit_and_settlement_recalc() -> None:
    """Valida POST /v1/claims/{id}/budgets: propiedad TALLER, 403/409, AuditLog y recálculo."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = create_app(settings_override=get_settings())

    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    taller_owner_id = uuid4()
    taller_other_id = uuid4()
    perito_id = uuid4()
    claim_id = uuid4()
    closed_claim_id = uuid4()
    now = datetime.now(UTC)

    taller_owner_email = f"taller-owner-{suffix}@redhomologada.ar"
    taller_other_email = f"taller-other-{suffix}@redhomologada.ar"
    perito_email = f"perito-sup-{suffix}@visioperitaje.ar"
    fraude_email = f"fraude-sup-{suffix}@visioperitaje.ar"
    pw = "SuppTest2026!"
    vin_prefix = f"SP{suffix[:6].upper()}"

    try:
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_id)
            session.add_all(
                [
                    Tenant(id=tenant_id, slug=f"sup-{suffix}", nombre="Tenant Sup", activo=True),
                    User(
                        id=taller_owner_id,
                        tenant_id=tenant_id,
                        email=taller_owner_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller Owner",
                        rol=UserRole.TALLER.value,
                        taller_codigo="TAL-OWN-1",
                        activo=True,
                    ),
                    User(
                        id=taller_other_id,
                        tenant_id=tenant_id,
                        email=taller_other_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller Ajeno",
                        rol=UserRole.TALLER.value,
                        taller_codigo="TAL-OTH-2",
                        activo=True,
                    ),
                    User(
                        id=perito_id,
                        tenant_id=tenant_id,
                        email=perito_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Perito Sup",
                        rol=UserRole.PERITO_AUDITOR.value,
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        email=fraude_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Fraude Sup",
                        rol=UserRole.GERENTE_ANTIFRAUDE.value,
                        activo=True,
                    ),
                ]
            )
            await session.flush()

            session.add_all(
                [
                    BaremoCesvi(
                        tenant_id=tenant_id,
                        codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                        severidad_dano=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL.value,
                        accion_oficial=TechnicalAction.REPARAR_Y_PINTAR.value,
                        horas_chapa_baremo=Decimal("4.00"),
                        panos_pintura_baremo=Decimal("1.00"),
                        tarifa_hora_chapa_ars=Decimal("40000.00"),
                        tarifa_pano_pintura_ars=Decimal("90000.00"),
                        version_baremo="CESVI-TEST-1",
                        vigente=True,
                    ),
                    BaremoCesvi(
                        tenant_id=tenant_id,
                        codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                        severidad_dano=PhysicalSeverity.RAYON_SUPERFICIAL.value,
                        accion_oficial=TechnicalAction.REPARAR_Y_PINTAR.value,
                        horas_chapa_baremo=Decimal("1.00"),
                        panos_pintura_baremo=Decimal("1.00"),
                        tarifa_hora_chapa_ars=Decimal("40000.00"),
                        tarifa_pano_pintura_ars=Decimal("90000.00"),
                        version_baremo="CESVI-TEST-1",
                        vigente=True,
                    ),
                    CatalogoRepuestosVin(
                        tenant_id=tenant_id,
                        vin_prefijo_wmi_vds=vin_prefix,
                        marca="Peugeot",
                        modelo="208",
                        anio=2024,
                        codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                        numero_parte_oem="GB-100",
                        descripcion_oem="Guardabarros OEM",
                        precio_lista_oem_ars=Decimal("400000.00"),
                        disponibilidad_stock=True,
                    ),
                ]
            )

            poliza_id = uuid4()
            vehiculo_id = uuid4()
            presup_id = uuid4()
            dictamen_id = uuid4()
            session.add(
                Poliza(
                    id=poliza_id,
                    tenant_id=tenant_id,
                    numero_poliza=f"POL-SUP-{suffix}",
                    asegurado_nombre="Asegurado Sup",
                    estado=PolizaEstado.VIGENTE.value,
                    cobertura_tipo="TODO_RIESGO",
                    suma_asegurada=Decimal("15000000.00"),
                    tipo_franquicia=FranquiciaTipo.FIJA.value,
                    valor_franquicia=Decimal("100000.00"),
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
                    vin=f"{vin_prefix}000000001",
                    patente=f"SP{suffix[:5].upper()}",
                    marca="Peugeot",
                    modelo="208",
                    anio=2024,
                )
            )
            await session.flush()
            session.add_all(
                [
                    Siniestro(
                        id=claim_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_id,
                        creado_por_user_id=taller_owner_id,
                        numero_siniestro=f"#SUP-{suffix}",
                        fecha_ocurrencia=now - timedelta(days=2),
                        fecha_denuncia=now - timedelta(days=1),
                        sla_vencimiento_art56=now + timedelta(days=29),
                        relato_denuncia="Daño frontal derecho e izquierdo.",
                        estado=SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                        flag_requiere_fosa_mecanica=True,
                    ),
                    Siniestro(
                        id=closed_claim_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_id,
                        creado_por_user_id=taller_owner_id,
                        numero_siniestro=f"#SUPC-{suffix}",
                        fecha_ocurrencia=now - timedelta(days=5),
                        fecha_denuncia=now - timedelta(days=4),
                        sla_vencimiento_art56=now + timedelta(days=26),
                        relato_denuncia="Caso ya liquidado.",
                        estado=SiniestroEstado.LIQUIDADO_OFICIAL.value,
                    ),
                ]
            )
            await session.flush()
            session.add(
                PresupuestoTaller(
                    id=presup_id,
                    tenant_id=tenant_id,
                    siniestro_id=claim_id,
                    taller_nombre="Taller Owner",
                    numero_presupuesto="PRE-V1",
                    moneda="ARS",
                    total_presupuestado=Decimal("450000.00"),
                )
            )
            await session.flush()
            session.add(
                ItemPresupuestoTaller(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    presupuesto_id=presup_id,
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                    descripcion_taller="Chapa y pintura v1",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR.value,
                    horas_chapa_cotizadas=Decimal("4.00"),
                    panos_pintura_cotizados=Decimal("1.00"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("450000.00"),
                    subtotal_item_cotizado=Decimal("450000.00"),
                )
            )
            session.add(
                DictamenPericialIA(
                    id=dictamen_id,
                    tenant_id=tenant_id,
                    siniestro_id=claim_id,
                    vlm_backend="mock",
                    vlm_model_tier=VlmModelTier.MOCK.value,
                    vlm_model_name="mock-vlm-1",
                    latency_ms=10,
                    prompt_tokens=10,
                    completion_tokens=10,
                    total_tokens=20,
                    telemetry_estimated_cost_usd=Decimal("0.000000"),
                    max_cosine_similarity=Decimal("0.0000"),
                    duplicate_detected=False,
                    raw_structured_response_json={},
                )
            )
            await session.flush()
            session.add_all(
                [
                    DeteccionPiezaIA(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        dictamen_id=dictamen_id,
                        codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                        display_name="Guardabarros Delantero Izquierdo",
                        severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL.value,
                        accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                        requiere_reemplazo=False,
                        bounding_box_normalized=[100, 100, 300, 300],
                        presente_en_inspeccion_previa=False,
                        confianza_perceptual=Decimal("0.9500"),
                    ),
                    DeteccionPiezaIA(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        dictamen_id=dictamen_id,
                        codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                        display_name="Paragolpes Delantero",
                        severidad_fisica=PhysicalSeverity.RAYON_SUPERFICIAL.value,
                        accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                        requiere_reemplazo=False,
                        bounding_box_normalized=[200, 200, 400, 400],
                        presente_en_inspeccion_previa=False,
                        confianza_perceptual=Decimal("0.9400"),
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                supp_payload = {
                    "taller_nombre": "Taller Owner",
                    "numero_presupuesto": "PRE-V2-AMP",
                    "moneda": "ARS",
                    "observaciones_taller": "Ampliación por hallazgo al desarmar en fosa EXC-06.",
                    "items": [
                        {
                            "codigo_pieza": "PIEZA_GUARDABARROS_DEL_IZQ",
                            "descripcion_taller": "Chapa y pintura guardabarros",
                            "accion_cotizada": "REPARAR_Y_PINTAR",
                            "horas_chapa_cotizadas": "4.00",
                            "panos_pintura_cotizados": "1.00",
                            "costo_repuesto_cotizado": "0.00",
                            "costo_mano_obra_cotizado": "450000.00",
                            "subtotal_item_cotizado": "450000.00",
                        },
                        {
                            "codigo_pieza": "PIEZA_PARAGOLPES_DEL",
                            "descripcion_taller": "Ampliación pintura paragolpes delantero",
                            "accion_cotizada": "REPARAR_Y_PINTAR",
                            "horas_chapa_cotizadas": "1.00",
                            "panos_pintura_cotizados": "1.00",
                            "costo_repuesto_cotizado": "0.00",
                            "costo_mano_obra_cotizado": "200000.00",
                            "subtotal_item_cotizado": "200000.00",
                        },
                    ],
                }

                # 401 sin token
                assert (
                    await client.post(f"/v1/claims/{claim_id}/budgets", json=supp_payload)
                ).status_code == 401

                hdr_owner = await _login(client, taller_owner_email, pw)
                hdr_other = await _login(client, taller_other_email, pw)
                hdr_perito = await _login(client, perito_email, pw)
                hdr_fraude = await _login(client, fraude_email, pw)

                # 403 TALLER ajeno
                assert (
                    await client.post(
                        f"/v1/claims/{claim_id}/budgets", headers=hdr_other, json=supp_payload
                    )
                ).status_code == 403

                # 409 en siniestro ya liquidado
                assert (
                    await client.post(
                        f"/v1/claims/{closed_claim_id}/budgets",
                        headers=hdr_owner,
                        json=supp_payload,
                    )
                ).status_code == 409

                # 201 ampliación por TALLER propietario
                r_sup = await client.post(
                    f"/v1/claims/{claim_id}/budgets",
                    headers=hdr_owner,
                    json=supp_payload,
                )
                assert r_sup.status_code == 201, r_sup.text
                sup_body = r_sup.json()
                assert sup_body["numero_presupuesto"] == "PRE-V2-AMP"
                assert sup_body["total_presupuestado"] == "650000.00"
                assert len(sup_body["items"]) == 2

                # Detail devuelve ambas versiones (v2 primero)
                r_detail = await client.get(f"/v1/claims/{claim_id}", headers=hdr_owner)
                assert r_detail.status_code == 200
                presups = r_detail.json()["presupuestos"]
                assert len(presups) == 2
                assert presups[0]["numero_presupuesto"] == "PRE-V2-AMP"

                # Recálculo usa v2 (650.000 taller vs 250.000 + 130.000 = 380.000 CESVI)
                r_calc = await client.post(
                    f"/v1/claims/{claim_id}/settlement/calculate",
                    headers=hdr_perito,
                )
                assert r_calc.status_code == 200, r_calc.text
                calc_body = r_calc.json()
                assert calc_body["presupuesto_taller_id"] == sup_body["id"]

                # 201 ampliación habilitada también para GERENTE_ANTIFRAUDE
                gerente_supp = {
                    **supp_payload,
                    "numero_presupuesto": "PRE-V3-GERENTE",
                }
                r_gerente_sup = await client.post(
                    f"/v1/claims/{claim_id}/budgets",
                    headers=hdr_fraude,
                    json=gerente_supp,
                )
                assert r_gerente_sup.status_code == 201, r_gerente_sup.text
                assert calc_body["total_presupuesto_taller"] == "650000.00"
                assert calc_body["total_baremo_cesvi"] == "380000.00"
                assert calc_body["monto_a_indemnizar_neto"] == "280000.00"

                # AuditLog registrado
                async with session_factory() as check_db:
                    await set_tenant_context(check_db, tenant_id)
                    logs = (
                        (
                            await check_db.execute(
                                select(AuditLog).where(
                                    AuditLog.tenant_id == tenant_id,
                                    AuditLog.accion == "BUDGET_SUPPLEMENT_CREATED",
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert len(logs) == 2
    finally:
        await _cleanup_tenant(session_factory, tenant_id)
        await engine.dispose()
