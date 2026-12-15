"""Pruebas de exportación PDF determinística (Dictamen Pericial y Orden de Reparación)."""

from __future__ import annotations

import ast
import io
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pypdf import PdfReader
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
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

_APP_ROOT = Path(__file__).resolve().parents[1] / "app"


def test_zero_float_usage_in_pdf_export_module() -> None:
    """Verifica ausencia absoluta de aritmética en punto flotante en pdf_export.py."""
    path = _APP_ROOT / "services" / "pdf_export.py"
    source = path.read_text(encoding="utf-8")
    assert re.search(r"\bfloat\b", source) is None, (
        "No se permite el uso ni la referencia a tipos flotantes en pdf_export.py"
    )
    tree = ast.parse(source, filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            pytest.fail(f"Literal numérico decimal no permitido en pdf_export.py: {node.value}")
        if isinstance(node, ast.Name) and node.id == "float":
            pytest.fail("Identificador no permitido en pdf_export.py")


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


@pytest.mark.asyncio
async def test_export_settlement_pdf_rbac_rls_and_content() -> None:
    """Valida RBAC 401/403/404, aislamiento multi-tenant y contenido PDF verificable."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = create_app(settings_override=get_settings())

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    suffix = tenant_a_id.hex[:8]
    perito_a_id = uuid4()
    taller_owner_id = uuid4()
    taller_other_id = uuid4()
    perito_b_id = uuid4()
    vehiculo_id = uuid4()
    poliza_id = uuid4()
    claim_id = uuid4()
    presup_id = uuid4()
    dictamen_id = uuid4()
    now = datetime.now(UTC)

    perito_a_email = f"perito-pdf-{suffix}@test.local"
    taller_own_email = f"taller-own-{suffix}@test.local"
    taller_oth_email = f"taller-oth-{suffix}@test.local"
    perito_b_email = f"perito-b-{suffix}@test.local"
    pw = "TestPdf1234!"
    vin_prefix = f"PF{suffix[:6].upper()}"
    claim_num = f"#PDF-{suffix.upper()}"

    try:
        async with session_factory() as session, session.begin():
            await set_tenant_context(session, tenant_a_id)
            session.add(
                Tenant(
                    id=tenant_a_id,
                    nombre="Aseguradora PDF Test A",
                    slug=f"pdf-test-a-{suffix}",
                    activo=True,
                )
            )
            await session.flush()

            pw_hash = hash_password(pw)
            session.add_all(
                [
                    User(
                        id=perito_a_id,
                        tenant_id=tenant_a_id,
                        email=perito_a_email,
                        nombre_completo="Perito PDF A",
                        rol=UserRole.PERITO_AUDITOR.value,
                        password_hash=pw_hash,
                        activo=True,
                    ),
                    User(
                        id=taller_owner_id,
                        tenant_id=tenant_a_id,
                        email=taller_own_email,
                        nombre_completo="Taller Propietario PDF",
                        rol=UserRole.TALLER.value,
                        taller_codigo="TAL-PDF-1",
                        password_hash=pw_hash,
                        activo=True,
                    ),
                    User(
                        id=taller_other_id,
                        tenant_id=tenant_a_id,
                        email=taller_oth_email,
                        nombre_completo="Taller Ajeno PDF",
                        rol=UserRole.TALLER.value,
                        taller_codigo="TAL-PDF-2",
                        password_hash=pw_hash,
                        activo=True,
                    ),
                    BaremoCesvi(
                        tenant_id=tenant_a_id,
                        version_baremo="CESVI-PDF-2026",
                        codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                        severidad_dano=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA.value,
                        accion_oficial=TechnicalAction.REEMPLAZAR.value,
                        horas_chapa_baremo=Decimal("2.50"),
                        panos_pintura_baremo=Decimal("1.50"),
                        tarifa_hora_chapa_ars=Decimal("28000.00"),
                        tarifa_pano_pintura_ars=Decimal("65000.00"),
                        vigente=True,
                    ),
                    CatalogoRepuestosVin(
                        tenant_id=tenant_a_id,
                        vin_prefijo_wmi_vds=vin_prefix,
                        marca="Ford",
                        modelo="Ranger",
                        anio=2025,
                        codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                        numero_parte_oem="FO-PDF-PD-001",
                        descripcion_oem="Paragolpes Delantero OEM",
                        precio_lista_oem_ars=Decimal("210000.00"),
                        disponibilidad_stock=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_a_id,
                        numero_poliza=f"POL-PDF-{suffix}",
                        asegurado_nombre="Empresa PDF S.A.",
                        estado=PolizaEstado.VIGENTE.value,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("32000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA.value,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=330),
                    ),
                ]
            )
            await session.flush()

            session.add(
                Vehiculo(
                    id=vehiculo_id,
                    tenant_id=tenant_a_id,
                    poliza_id=poliza_id,
                    vin=f"{vin_prefix}000000001",
                    patente=f"PF{suffix[:5].upper()}",
                    marca="Ford",
                    modelo="Ranger",
                    anio=2025,
                )
            )
            await session.flush()

            session.add(
                Siniestro(
                    id=claim_id,
                    tenant_id=tenant_a_id,
                    vehiculo_id=vehiculo_id,
                    creado_por_user_id=taller_owner_id,
                    numero_siniestro=claim_num,
                    estado=SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                    fecha_ocurrencia=now - timedelta(days=2),
                    fecha_denuncia=now - timedelta(days=1),
                    sla_vencimiento_art56=now + timedelta(days=29),
                    relato_denuncia="Choque frontal en estacionamiento.",
                )
            )
            await session.flush()

            session.add(
                PresupuestoTaller(
                    id=presup_id,
                    tenant_id=tenant_a_id,
                    siniestro_id=claim_id,
                    taller_nombre="Taller Propietario PDF",
                    taller_cuit="30-55555555-5",
                    numero_presupuesto="PRE-PDF-001",
                    moneda="ARS",
                    total_presupuestado=Decimal("520000.00"),
                    items=[
                        ItemPresupuestoTaller(
                            id=uuid4(),
                            tenant_id=tenant_a_id,
                            codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                            descripcion_taller="Sustitución paragolpes delantero",
                            accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                            horas_chapa_cotizadas=Decimal("4.00"),
                            panos_pintura_cotizados=Decimal("2.00"),
                            costo_repuesto_cotizado=Decimal("320000.00"),
                            costo_mano_obra_cotizado=Decimal("200000.00"),
                            subtotal_item_cotizado=Decimal("520000.00"),
                        )
                    ],
                )
            )
            session.add(
                DictamenPericialIA(
                    id=dictamen_id,
                    tenant_id=tenant_a_id,
                    siniestro_id=claim_id,
                    vlm_backend="mock",
                    vlm_model_tier=VlmModelTier.MOCK.value,
                    vlm_model_name="visio-mock-v1",
                    latency_ms=100,
                    prompt_tokens=80,
                    completion_tokens=40,
                    total_tokens=120,
                    telemetry_estimated_cost_usd=Decimal("0.000000"),
                    detecciones=[
                        DeteccionPiezaIA(
                            id=uuid4(),
                            tenant_id=tenant_a_id,
                            codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                            display_name="Paragolpes delantero",
                            severidad_fisica=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA.value,
                            accion_tecnica_prescrita=TechnicalAction.REEMPLAZAR.value,
                            requiere_reemplazo=True,
                            confianza_perceptual=Decimal("0.9400"),
                            presente_en_inspeccion_previa=False,
                            notas_fisicas="Impacto frontal severo",
                        )
                    ],
                )
            )

        async with session_factory() as session_b, session_b.begin():
            await set_tenant_context(session_b, tenant_b_id)
            session_b.add(
                Tenant(
                    id=tenant_b_id,
                    nombre="Aseguradora PDF Test B",
                    slug=f"pdf-test-b-{suffix}",
                    activo=True,
                )
            )
            await session_b.flush()
            session_b.add(
                User(
                    id=perito_b_id,
                    tenant_id=tenant_b_id,
                    email=perito_b_email,
                    nombre_completo="Perito Tenant B",
                    rol=UserRole.PERITO_AUDITOR.value,
                    password_hash=hash_password(pw),
                    activo=True,
                )
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                hdr_perito_a = await _login(client, perito_a_email, pw)
                hdr_taller_own = await _login(client, taller_own_email, pw)
                hdr_taller_oth = await _login(client, taller_oth_email, pw)
                hdr_perito_b = await _login(client, perito_b_email, pw)

                # 1. Sin token -> 401
                r_unauth = await client.get(f"/v1/claims/{claim_id}/settlement/export-pdf")
                assert r_unauth.status_code == 401

                # 2. Cross-tenant -> 404
                r_cross = await client.get(
                    f"/v1/claims/{claim_id}/settlement/export-pdf",
                    headers=hdr_perito_b,
                )
                assert r_cross.status_code == 404

                # 3. Antes de calcular liquidación -> 404 para Perito y 403 para Taller
                r_no_liq = await client.get(
                    f"/v1/claims/{claim_id}/settlement/export-pdf",
                    headers=hdr_perito_a,
                )
                assert r_no_liq.status_code == 404

                # 4. Calcular liquidación en borrador
                r_calc = await client.post(
                    f"/v1/claims/{claim_id}/settlement/calculate",
                    headers=hdr_perito_a,
                    json={},
                )
                assert r_calc.status_code == 200, r_calc.text

                # 5. Taller propietario con liquidación BORRADOR -> 403
                r_taller_draft = await client.get(
                    f"/v1/claims/{claim_id}/settlement/export-pdf",
                    headers=hdr_taller_own,
                )
                assert r_taller_draft.status_code == 403

                # 6. Perito descarga Dictamen PDF en BORRADOR -> 200 %PDF-
                r_perito_pdf = await client.get(
                    f"/v1/claims/{claim_id}/settlement/export-pdf",
                    headers=hdr_perito_a,
                )
                assert r_perito_pdf.status_code == 200, r_perito_pdf.text
                assert r_perito_pdf.headers["content-type"].startswith("application/pdf")
                assert r_perito_pdf.headers["x-document-kind"] == "DICTAMEN_PERICIAL"
                assert r_perito_pdf.content.startswith(b"%PDF-")

                reader_draft = PdfReader(io.BytesIO(r_perito_pdf.content))
                text_draft = "\n".join(page.extract_text() or "" for page in reader_draft.pages)
                assert claim_num in text_draft
                assert "DICTAMEN PERICIAL OFICIAL" in text_draft
                assert "PENDIENTE DE APROBACION OFICIAL" in text_draft

                # 7. Aprobar oficialmente la liquidación (sign-off)
                r_sign = await client.post(
                    f"/v1/claims/{claim_id}/sign-off",
                    headers=hdr_perito_a,
                    json={
                        "decision": "APROBAR",
                        "motivo": "Aprobación oficial para test PDF",
                    },
                )
                assert r_sign.status_code == 200, r_sign.text
                erp_sha256 = r_sign.json()["erp_payload_json"]["sha256_integrity"]

                # 8. Taller ajeno del mismo tenant sigue recibiendo 403
                r_other_taller = await client.get(
                    f"/v1/claims/{claim_id}/settlement/export-pdf",
                    headers=hdr_taller_oth,
                )
                assert r_other_taller.status_code == 403

                # 9. Taller propietario descarga Orden Oficial de Reparación -> 200 %PDF-
                r_order_pdf = await client.get(
                    f"/v1/claims/{claim_id}/settlement/export-pdf",
                    headers=hdr_taller_own,
                )
                assert r_order_pdf.status_code == 200, r_order_pdf.text
                assert r_order_pdf.headers["x-document-kind"] == "ORDEN_REPARACION"
                assert r_order_pdf.content.startswith(b"%PDF-")

                reader_order = PdfReader(io.BytesIO(r_order_pdf.content))
                text_order = "\n".join(page.extract_text() or "" for page in reader_order.pages)
                assert "ORDEN OFICIAL DE REPARACION" in text_order
                assert claim_num in text_order
                assert erp_sha256 in text_order
                assert "FO-PDF-PD-001" in text_order
    finally:
        await _cleanup_tenant(session_factory, tenant_a_id)
        await _cleanup_tenant(session_factory, tenant_b_id)
        await engine.dispose()
