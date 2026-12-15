"""Suite de pruebas para ABM Baremo CESVI (Excel), Catálogo OEM por VIN y Usuarios."""

from __future__ import annotations

import ast
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import openpyxl
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AuditLog,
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

_BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_xlsx_bytes(rows: list[list[Any]], *, headers: list[str] | None = None) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Baremo_CESVI"
    ws.append(
        headers
        or [
            "codigo_pieza",
            "severidad_dano",
            "accion_oficial",
            "horas_chapa_baremo",
            "panos_pintura_baremo",
            "tarifa_hora_chapa_ars",
            "tarifa_pano_pintura_ars",
            "version_baremo",
        ]
    )
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


async def _login(client: httpx.AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post("/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _cleanup_tenant_graph(session_factory: Any, tenant_id: UUID) -> None:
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
        await session.execute(
            text("DELETE FROM tenants WHERE id = :tid"),
            {"tid": tenant_id},
        )


def test_zero_float_usage_in_admin_modules() -> None:
    """Verifica por AST y regex que no exista ningún float en módulos admin/Excel."""
    targets = (
        _BACKEND_ROOT / "app" / "schemas" / "admin.py",
        _BACKEND_ROOT / "app" / "services" / "baremo_excel.py",
        _BACKEND_ROOT / "app" / "api" / "v1" / "admin.py",
    )
    pattern = re.compile(r"\bfloat\b")
    for path in targets:
        source = path.read_text(encoding="utf-8")
        assert pattern.search(source) is None, f"Se detectó token 'float' en {path}"
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                raise AssertionError(f"Literal punto flotante en {path}: {node.value}")
            if isinstance(node, ast.Name) and node.id == "float":
                raise AssertionError(f"Referencia a 'float' en {path}")


async def test_baremo_excel_template_download_and_rbac() -> None:
    """Valida descarga .xlsx oficial del baremo vigente y control RBAC 401/403."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = create_app(settings_override=get_settings())

    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                r_anon = await client.get("/v1/admin/baremo/template-xlsx")
                assert r_anon.status_code == 401

                hdr_taller = await _login(client, "taller@redhomologada.ar", "Taller2026!")
                hdr_perito = await _login(client, "perito@visioperitaje.ar", "Perito2026!")
                hdr_fraude = await _login(client, "fraude@visioperitaje.ar", "Fraude2026!")

                r_taller = await client.get("/v1/admin/baremo/template-xlsx", headers=hdr_taller)
                assert r_taller.status_code == 403

                for hdr in (hdr_perito, hdr_fraude):
                    resp = await client.get("/v1/admin/baremo/template-xlsx", headers=hdr)
                    assert resp.status_code == 200
                    assert resp.content.startswith(b"PK\x03\x04")
                    wb = openpyxl.load_workbook(BytesIO(resp.content), data_only=True)
                    try:
                        assert "Baremo_CESVI" in wb.sheetnames
                        assert "Catalogo_Referencia" in wb.sheetnames
                        rows = list(wb["Baremo_CESVI"].iter_rows(values_only=True))
                        assert len(rows) == 49  # 1 encabezado + 48 reglas seedeadas
                    finally:
                        wb.close()
    finally:
        await engine.dispose()


async def test_baremo_excel_import_validation_rbac_rls_and_settlement_recalc() -> None:
    """Valida importación Excel CESVI, OEM por VIN, RLS y recálculo Decimal exacto."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = create_app(settings_override=get_settings())

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    suffix_a = tenant_a_id.hex[:8]
    suffix_b = tenant_b_id.hex[:8]

    fraude_a_email = f"fraude-a-{suffix_a}@visioperitaje.ar"
    perito_a_email = f"perito-a-{suffix_a}@visioperitaje.ar"
    taller_a_email = f"taller-a-{suffix_a}@visioperitaje.ar"
    fraude_b_email = f"fraude-b-{suffix_b}@visioperitaje.ar"
    pw = "AdminTest2026!"

    claim_a_id = uuid4()
    vin_prefix_a = f"T9A{suffix_a[:5].upper()}"
    now = datetime.now(UTC)

    try:
        async with session_factory() as setup_a, setup_a.begin():
            await set_tenant_context(setup_a, tenant_a_id)
            setup_a.add_all(
                [
                    Tenant(
                        id=tenant_a_id,
                        slug=f"adm-a-{suffix_a}",
                        nombre="Tenant Admin A",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=fraude_a_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Gerente A",
                        rol=UserRole.GERENTE_ANTIFRAUDE.value,
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=perito_a_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Perito A",
                        rol=UserRole.PERITO_AUDITOR.value,
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=taller_a_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Taller A",
                        rol=UserRole.TALLER.value,
                        taller_codigo="TAL-A-01",
                        activo=True,
                    ),
                ]
            )
            await setup_a.flush()

            poliza_id = uuid4()
            vehiculo_id = uuid4()
            presup_id = uuid4()
            dictamen_id = uuid4()
            setup_a.add(
                Poliza(
                    id=poliza_id,
                    tenant_id=tenant_a_id,
                    numero_poliza=f"POL-ADM-{suffix_a}",
                    asegurado_nombre="Cliente Baremo Excel",
                    estado=PolizaEstado.VIGENTE.value,
                    cobertura_tipo="TODO_RIESGO",
                    suma_asegurada=Decimal("15000000.00"),
                    tipo_franquicia=FranquiciaTipo.FIJA.value,
                    valor_franquicia=Decimal("100000.00"),
                    vigencia_desde=now - timedelta(days=30),
                    vigencia_hasta=now + timedelta(days=335),
                )
            )
            await setup_a.flush()
            setup_a.add(
                Vehiculo(
                    id=vehiculo_id,
                    tenant_id=tenant_a_id,
                    poliza_id=poliza_id,
                    vin=f"{vin_prefix_a}000000001",
                    patente=f"AD{suffix_a[:5].upper()}",
                    marca="Peugeot",
                    modelo="208",
                    anio=2024,
                )
            )
            await setup_a.flush()
            setup_a.add(
                Siniestro(
                    id=claim_a_id,
                    tenant_id=tenant_a_id,
                    vehiculo_id=vehiculo_id,
                    numero_siniestro=f"#ADM-{suffix_a}",
                    fecha_ocurrencia=now - timedelta(days=3),
                    fecha_denuncia=now - timedelta(days=2),
                    sla_vencimiento_art56=now + timedelta(days=28),
                    relato_denuncia="Impacto frontal contra columna en cochera.",
                    estado=SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                )
            )
            await setup_a.flush()
            setup_a.add(
                PresupuestoTaller(
                    id=presup_id,
                    tenant_id=tenant_a_id,
                    siniestro_id=claim_a_id,
                    taller_nombre="Taller A",
                    numero_presupuesto=f"PR-{suffix_a}",
                    moneda="ARS",
                    total_presupuestado=Decimal("1200000.00"),
                )
            )
            await setup_a.flush()
            setup_a.add(
                ItemPresupuestoTaller(
                    id=uuid4(),
                    tenant_id=tenant_a_id,
                    presupuesto_id=presup_id,
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                    descripcion_taller="Reemplazo paragolpes delantero OEM",
                    accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                    horas_chapa_cotizadas=Decimal("5.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("700000.00"),
                    costo_mano_obra_cotizado=Decimal("500000.00"),
                    subtotal_item_cotizado=Decimal("1200000.00"),
                )
            )
            setup_a.add(
                DictamenPericialIA(
                    id=dictamen_id,
                    tenant_id=tenant_a_id,
                    siniestro_id=claim_a_id,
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
            await setup_a.flush()
            setup_a.add(
                DeteccionPiezaIA(
                    id=uuid4(),
                    tenant_id=tenant_a_id,
                    dictamen_id=dictamen_id,
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                    display_name="Paragolpes Delantero",
                    severidad_fisica=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA.value,
                    accion_tecnica_prescrita=TechnicalAction.REEMPLAZAR.value,
                    requiere_reemplazo=True,
                    bounding_box_normalized=[100, 100, 400, 400],
                    presente_en_inspeccion_previa=False,
                    confianza_perceptual=Decimal("0.9700"),
                )
            )

        async with session_factory() as setup_b, setup_b.begin():
            await set_tenant_context(setup_b, tenant_b_id)
            setup_b.add_all(
                [
                    Tenant(
                        id=tenant_b_id,
                        slug=f"adm-b-{suffix_b}",
                        nombre="Tenant Admin B",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_b_id,
                        email=fraude_b_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Gerente B",
                        rol=UserRole.GERENTE_ANTIFRAUDE.value,
                        activo=True,
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_fraude_a = await _login(client, fraude_a_email, pw)
                hdr_perito_a = await _login(client, perito_a_email, pw)
                hdr_taller_a = await _login(client, taller_a_email, pw)
                hdr_fraude_b = await _login(client, fraude_b_email, pw)

                # 1. Crear OEM por VIN para Tenant A (403 para Perito/Taller, 409 duplicado)
                oem_payload = {
                    "vin_prefijo_wmi_vds": vin_prefix_a,
                    "marca": "Peugeot",
                    "modelo": "208",
                    "anio": 2024,
                    "codigo_pieza": "PIEZA_PARAGOLPES_DEL",
                    "numero_parte_oem": "98401234-A",
                    "descripcion_oem": "Paragolpes Delantero OEM",
                    "precio_lista_oem_ars": "500000.00",
                    "disponibilidad_stock": True,
                }
                assert (
                    await client.post("/v1/admin/oem-parts", headers=hdr_perito_a, json=oem_payload)
                ).status_code == 403
                assert (
                    await client.post("/v1/admin/oem-parts", headers=hdr_taller_a, json=oem_payload)
                ).status_code == 403

                r_oem = await client.post(
                    "/v1/admin/oem-parts", headers=hdr_fraude_a, json=oem_payload
                )
                assert r_oem.status_code == 201, r_oem.text
                oem_part_id = r_oem.json()["id"]

                r_oem_dup = await client.post(
                    "/v1/admin/oem-parts", headers=hdr_fraude_a, json=oem_payload
                )
                assert r_oem_dup.status_code == 409

                # 2. Importación Excel: RBAC 403 para Perito/Taller
                valid_v1_xlsx = _make_xlsx_bytes(
                    [
                        [
                            "PIEZA_PARAGOLPES_DEL",
                            "PLIEGUE_ESTRUCTURAL_O_ROTURA",
                            "REEMPLAZAR",
                            "2.00",
                            "1.00",
                            "40000.00",
                            "90000.00",
                            "CESVI-AR-2026.1",
                        ]
                    ]
                )
                assert (
                    await client.post(
                        "/v1/admin/baremo/import-excel",
                        headers=hdr_perito_a,
                        files={"file": ("baremo.xlsx", valid_v1_xlsx, "application/octet-stream")},
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/v1/admin/baremo/import-excel",
                        headers=hdr_taller_a,
                        files={"file": ("baremo.xlsx", valid_v1_xlsx, "application/octet-stream")},
                    )
                ).status_code == 403

                # Archivo corrupto -> 422
                r_bad_zip = await client.post(
                    "/v1/admin/baremo/import-excel",
                    headers=hdr_fraude_a,
                    files={"file": ("corrupt.xlsx", b"not-a-zip", "application/octet-stream")},
                )
                assert r_bad_zip.status_code == 422

                # Excel con pieza inválida y tarifa negativa -> 422 estructurado sin grabar en DB
                invalid_xlsx = _make_xlsx_bytes(
                    [
                        [
                            "PIEZA_INEXISTENTE",
                            "PLIEGUE_ESTRUCTURAL_O_ROTURA",
                            "REEMPLAZAR",
                            "2.00",
                            "1.00",
                            "-100",
                            "90000.00",
                            "CESVI-AR-BAD",
                        ]
                    ]
                )
                r_bad_rows = await client.post(
                    "/v1/admin/baremo/import-excel",
                    headers=hdr_fraude_a,
                    files={"file": ("bad.xlsx", invalid_xlsx, "application/octet-stream")},
                )
                assert r_bad_rows.status_code == 422
                assert len(r_bad_rows.json()["error"]["details"]["errors"]) == 2
                assert (
                    await client.get("/v1/admin/baremo", headers=hdr_fraude_a)
                ).json()["total"] == 0

                # Subir Excel oficial v1 válido -> 200
                r_imp_v1 = await client.post(
                    "/v1/admin/baremo/import-excel",
                    headers=hdr_fraude_a,
                    files={
                        "file": ("cesvi_2026_1.xlsx", valid_v1_xlsx, "application/octet-stream")
                    },
                    data={"replace_active_version": "true"},
                )
                assert r_imp_v1.status_code == 200, r_imp_v1.text
                imp_v1 = r_imp_v1.json()
                assert imp_v1["version_baremo"] == "CESVI-AR-2026.1"
                assert imp_v1["inserted_count"] == 1
                assert imp_v1["updated_count"] == 0

                # Cálculo v1: 500.000 + (2*40.000) + (1*90.000) = 670.000; neto = 570.000
                r_settle_1 = await client.post(
                    f"/v1/claims/{claim_a_id}/settlement/calculate",
                    headers=hdr_perito_a,
                )
                assert r_settle_1.status_code == 200, r_settle_1.text
                assert r_settle_1.json()["total_baremo_cesvi"] == "670000.00"
                assert r_settle_1.json()["monto_a_indemnizar_neto"] == "570000.00"

                # Excel v2 con nuevas tarifas + editar OEM a 550.000 -> recálculo al centavo
                valid_v2_xlsx = _make_xlsx_bytes(
                    [
                        [
                            "PIEZA_PARAGOLPES_DEL",
                            "PLIEGUE_ESTRUCTURAL_O_ROTURA",
                            "REEMPLAZAR",
                            "2.50",
                            "1.00",
                            "$ 50.000,00",
                            "100000.00",
                            "CESVI-AR-2026.2",
                        ]
                    ]
                )
                r_imp_v2 = await client.post(
                    "/v1/admin/baremo/import-excel",
                    headers=hdr_fraude_a,
                    files={
                        "file": ("cesvi_2026_2.xlsx", valid_v2_xlsx, "application/octet-stream")
                    },
                    data={"replace_active_version": "true"},
                )
                assert r_imp_v2.status_code == 200, r_imp_v2.text
                assert r_imp_v2.json()["deactivated_previous_count"] == 1

                r_oem_patch = await client.patch(
                    f"/v1/admin/oem-parts/{oem_part_id}",
                    headers=hdr_fraude_a,
                    json={"precio_lista_oem_ars": "550000.00", "motivo": "Lista OEM actualizada"},
                )
                assert r_oem_patch.status_code == 200
                assert r_oem_patch.json()["precio_lista_oem_ars"] == "550000.00"

                # Nuevo cálculo: 550.000 + (2.50 * 50.000) + (1 * 100.000) = 775.000; neto = 675.000
                r_settle_2 = await client.post(
                    f"/v1/claims/{claim_a_id}/settlement/calculate",
                    headers=hdr_perito_a,
                )
                assert r_settle_2.status_code == 200, r_settle_2.text
                assert r_settle_2.json()["total_baremo_cesvi"] == "775000.00"
                assert r_settle_2.json()["monto_a_indemnizar_neto"] == "675000.00"

                # Bulk tariff update sobre v2 vigente
                r_bulk = await client.post(
                    "/v1/admin/baremo/bulk-tariffs",
                    headers=hdr_fraude_a,
                    json={
                        "tarifa_hora_chapa_ars": "52000.00",
                        "motivo": "Ajuste paritario mensual",
                    },
                )
                assert r_bulk.status_code == 200
                assert r_bulk.json()["updated_count"] == 1

                # Aislamiento RLS Tenant B
                r_b_baremo = await client.get("/v1/admin/baremo", headers=hdr_fraude_b)
                assert r_b_baremo.json()["total"] == 0
                assert (
                    await client.get("/v1/admin/oem-parts", headers=hdr_fraude_b)
                ).json()["total"] == 0
                assert (
                    await client.patch(
                        f"/v1/admin/oem-parts/{oem_part_id}",
                        headers=hdr_fraude_b,
                        json={"precio_lista_oem_ars": "1.00"},
                    )
                ).status_code == 404

                # Verificar trazas AuditLog en DB para Tenant A
                async with session_factory() as check_db:
                    await set_tenant_context(check_db, tenant_a_id)
                    logs = (
                        (
                            await check_db.execute(
                                select(AuditLog).where(AuditLog.tenant_id == tenant_a_id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    actions = {log.accion for log in logs}
                    assert "BAREMO_EXCEL_IMPORTED" in actions
                    assert "BAREMO_BULK_TARIFFS_UPDATED" in actions
                    assert "OEM_PART_CREATED" in actions
                    assert "OEM_PART_UPDATED" in actions
    finally:
        await _cleanup_tenant_graph(session_factory, tenant_a_id)
        await _cleanup_tenant_graph(session_factory, tenant_b_id)
        await engine.dispose()


async def test_admin_users_crud_deactivation_login_and_rls() -> None:
    """Valida alta/edición/baja de usuarios por GERENTE_ANTIFRAUDE, bloqueo de login y RLS."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)
    app = create_app(settings_override=get_settings())

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    suffix_a = tenant_a_id.hex[:8]
    suffix_b = tenant_b_id.hex[:8]

    fraude_a_id = uuid4()
    fraude_a_email = f"usr-fraude-a-{suffix_a}@visioperitaje.ar"
    perito_a_email = f"usr-perito-a-{suffix_a}@visioperitaje.ar"
    fraude_b_email = f"usr-fraude-b-{suffix_b}@visioperitaje.ar"
    created_email = f"nuevo-taller-{suffix_a}@redhomologada.ar"
    pw = "UserTest2026!"

    try:
        async with session_factory() as setup_a, setup_a.begin():
            await set_tenant_context(setup_a, tenant_a_id)
            setup_a.add_all(
                [
                    Tenant(
                        id=tenant_a_id,
                        slug=f"usr-a-{suffix_a}",
                        nombre="Tenant Users A",
                        activo=True,
                    ),
                    User(
                        id=fraude_a_id,
                        tenant_id=tenant_a_id,
                        email=fraude_a_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Gerente Users A",
                        rol=UserRole.GERENTE_ANTIFRAUDE.value,
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=perito_a_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Perito Users A",
                        rol=UserRole.PERITO_AUDITOR.value,
                        activo=True,
                    ),
                ]
            )

        async with session_factory() as setup_b, setup_b.begin():
            await set_tenant_context(setup_b, tenant_b_id)
            setup_b.add_all(
                [
                    Tenant(
                        id=tenant_b_id,
                        slug=f"usr-b-{suffix_b}",
                        nombre="Tenant Users B",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_b_id,
                        email=fraude_b_email,
                        password_hash=hash_password(pw),
                        nombre_completo="Gerente Users B",
                        rol=UserRole.GERENTE_ANTIFRAUDE.value,
                        activo=True,
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                hdr_fraude_a = await _login(client, fraude_a_email, pw)
                hdr_perito_a = await _login(client, perito_a_email, pw)
                hdr_fraude_b = await _login(client, fraude_b_email, pw)

                # Perito no puede listar ni crear usuarios
                r_perito_users = await client.get("/v1/admin/users", headers=hdr_perito_a)
                assert r_perito_users.status_code == 403
                assert (
                    await client.post(
                        "/v1/admin/users",
                        headers=hdr_perito_a,
                        json={
                            "email": created_email,
                            "password": "TallerPassword1!",
                            "nombre_completo": "Taller Nuevo",
                            "rol": "TALLER",
                            "taller_codigo": "TAL-NEW-1",
                        },
                    )
                ).status_code == 403

                # Alta de usuario TALLER -> 201 y login operativo
                r_create = await client.post(
                    "/v1/admin/users",
                    headers=hdr_fraude_a,
                    json={
                        "email": created_email,
                        "password": "TallerPassword1!",
                        "nombre_completo": "Taller Regional Norte",
                        "rol": "TALLER",
                        "taller_codigo": "tal-norte-09",
                    },
                )
                assert r_create.status_code == 201, r_create.text
                created_user = r_create.json()
                assert created_user["taller_codigo"] == "TAL-NORTE-09"
                assert "password_hash" not in created_user

                await _login(client, created_email, "TallerPassword1!")

                # Auto-desactivación / auto-degradación bloqueada -> 409
                assert (
                    await client.patch(
                        f"/v1/admin/users/{fraude_a_id}",
                        headers=hdr_fraude_a,
                        json={"activo": False},
                    )
                ).status_code == 409
                assert (
                    await client.patch(
                        f"/v1/admin/users/{fraude_a_id}",
                        headers=hdr_fraude_a,
                        json={"rol": "PERITO_AUDITOR"},
                    )
                ).status_code == 409

                # Editar + desactivar usuario creado -> bloquea login siguiente con 401
                r_deact = await client.patch(
                    f"/v1/admin/users/{created_user['id']}",
                    headers=hdr_fraude_a,
                    json={
                        "activo": False,
                        "password": "TallerPassword2!",
                        "motivo": "Baja operativa del taller",
                    },
                )
                assert r_deact.status_code == 200
                assert r_deact.json()["activo"] is False

                r_login_blocked = await client.post(
                    "/v1/auth/login",
                    json={"email": created_email, "password": "TallerPassword2!"},
                )
                assert r_login_blocked.status_code == 401

                # Aislamiento RLS Tenant B
                users_b = (await client.get("/v1/admin/users", headers=hdr_fraude_b)).json()
                assert users_b["total"] == 1
                assert users_b["items"][0]["email"] == fraude_b_email
                assert (
                    await client.patch(
                        f"/v1/admin/users/{created_user['id']}",
                        headers=hdr_fraude_b,
                        json={"activo": True},
                    )
                ).status_code == 404

                # AuditLog nunca almacena password ni hash Argon2
                async with session_factory() as check_db:
                    await set_tenant_context(check_db, tenant_a_id)
                    logs = (
                        (
                            await check_db.execute(
                                select(AuditLog).where(
                                    AuditLog.tenant_id == tenant_a_id,
                                    AuditLog.entidad == "users",
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert len(logs) == 2
                    serialized = json.dumps([log.valores_nuevos_json for log in logs])
                    assert "TallerPassword" not in serialized
                    assert "$argon2" not in serialized
    finally:
        await _cleanup_tenant_graph(session_factory, tenant_a_id)
        await _cleanup_tenant_graph(session_factory, tenant_b_id)
        await engine.dispose()
