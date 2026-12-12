"""Pruebas de endpoints /v1/vehicles: listado multi-tenant, RBAC, alta OEM y siniestros."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    CatalogoRepuestosVin,
    PieceCode,
    Tenant,
    User,
    UserRole,
)
from app.seeds.seed_data import DEMO_USERS_CREDENTIALS, seed_demo_data


async def _cleanup_test_tenant(session_factory, tenant_id: UUID) -> None:
    """Elimina de forma ordenada todas las filas pertenecientes al tenant de prueba."""
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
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
            text("DELETE FROM catalogo_repuestos_vin WHERE tenant_id = :tid"),
            {"tid": tenant_id},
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


async def test_vehicles_list_returns_seeded_vehicles_for_all_roles() -> None:
    """Valida que los 3 roles del tenant demo consultan los 4 vehículos seedeados y su OEM."""
    base_settings = get_settings()
    engine = create_db_engine(base_settings)
    session_factory = create_session_factory(engine)
    await seed_demo_data(session_factory)

    app = create_app(base_settings)
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                assert (await client.get("/v1/vehicles")).status_code == 401

                for cred in DEMO_USERS_CREDENTIALS:
                    login_res = await client.post(
                        "/v1/auth/login",
                        json={"email": cred.email, "password": cred.password},
                    )
                    assert login_res.status_code == 200
                    token = login_res.json()["access_token"]

                    list_res = await client.get(
                        "/v1/vehicles",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    assert list_res.status_code == 200
                    payload = list_res.json()
                    assert payload["total"] >= 4

                    by_patente = {item["patente"]: item for item in payload["items"]}
                    for seeded_patente in ("AF-324-KP", "AG-112-TR", "AF-901-MM", "AE-550-ZX"):
                        assert seeded_patente in by_patente
                        assert by_patente[seeded_patente]["oem_catalog_ready"] is True
                        assert by_patente[seeded_patente]["oem_parts_count"] == len(PieceCode)
    finally:
        await engine.dispose()


async def test_vehicles_create_rbac_oem_autogen_and_claim_integration() -> None:
    """Valida RBAC, autogeneración de 12 repuestos OEM, conflictos 409, alta de siniestro y RLS."""
    base_settings = get_settings()
    engine = create_db_engine(base_settings)
    session_factory = create_session_factory(engine)

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    suffix_a = tenant_a_id.hex[:8]
    suffix_b = tenant_b_id.hex[:8]
    pw = "VehiclesTest#2026"
    pw_hash = hash_password(pw)
    now = datetime.now(UTC)

    perito_a_email = f"perito-a-{suffix_a}@visioperitaje.ar"
    taller_a_email = f"taller-a-{suffix_a}@visioperitaje.ar"
    gerente_a_email = f"gerente-a-{suffix_a}@visioperitaje.ar"
    perito_b_email = f"perito-b-{suffix_b}@visioperitaje.ar"

    patente_1 = f"AD{suffix_a[:3].upper()}11"
    patente_2 = f"AD{suffix_a[:3].upper()}22"
    vin_1 = "9BWZZZ377VT004251"
    vin_2 = "9BWZZZ377VT004252"
    poliza_1 = f"POL-A-{suffix_a}-1"
    poliza_2 = f"POL-A-{suffix_a}-2"

    app = create_app(base_settings)

    try:
        async with session_factory() as setup_a, setup_a.begin():
            await set_tenant_context(setup_a, tenant_a_id)
            setup_a.add_all(
                [
                    Tenant(
                        id=tenant_a_id,
                        slug=f"veh-test-a-{suffix_a}",
                        nombre="Aseguradora Vehículos A",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=perito_a_email,
                        password_hash=pw_hash,
                        nombre_completo="Perito Tenant A",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=taller_a_email,
                        password_hash=pw_hash,
                        nombre_completo="Taller Tenant A",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-A",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_a_id,
                        email=gerente_a_email,
                        password_hash=pw_hash,
                        nombre_completo="Gerente Tenant A",
                        rol=UserRole.GERENTE_ANTIFRAUDE,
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
                        slug=f"veh-test-b-{suffix_b}",
                        nombre="Aseguradora Vehículos B",
                        activo=True,
                    ),
                    User(
                        id=uuid4(),
                        tenant_id=tenant_b_id,
                        email=perito_b_email,
                        password_hash=pw_hash,
                        nombre_completo="Perito Tenant B",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                ]
            )

        vehicle_payload_1 = {
            "patente": patente_1,
            "vin": vin_1,
            "marca": "Volkswagen",
            "modelo": "Virtus",
            "version": "Highline AT",
            "anio": 2024,
            "color": "Gris Platino",
            "segmento_oem": "SEDAN",
            "poliza": {
                "numero_poliza": poliza_1,
                "asegurado_nombre": "María Laura Gómez",
                "cobertura_tipo": "TODO_RIESGO_CON_FRANQUICIA",
                "suma_asegurada": "22500000.00",
                "tipo_franquicia": "FIJA",
                "valor_franquicia": "180000.00",
            },
        }

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Sin token -> 401
                no_auth_res = await client.post("/v1/vehicles", json=vehicle_payload_1)
                assert no_auth_res.status_code == 401

                perito_a_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": perito_a_email, "password": pw}
                    )
                ).json()["access_token"]
                taller_a_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": taller_a_email, "password": pw}
                    )
                ).json()["access_token"]
                gerente_a_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": gerente_a_email, "password": pw}
                    )
                ).json()["access_token"]
                perito_b_token = (
                    await client.post(
                        "/v1/auth/login", json={"email": perito_b_email, "password": pw}
                    )
                ).json()["access_token"]

                # RBAC: TALLER y GERENTE_ANTIFRAUDE no pueden crear vehículos -> 403
                assert (
                    await client.post(
                        "/v1/vehicles",
                        headers={"Authorization": f"Bearer {taller_a_token}"},
                        json=vehicle_payload_1,
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/v1/vehicles",
                        headers={"Authorization": f"Bearer {gerente_a_token}"},
                        json=vehicle_payload_1,
                    )
                ).status_code == 403

                # Alta válida por PERITO_AUDITOR -> 201 + 12 OEM
                res_1 = await client.post(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_a_token}"},
                    json=vehicle_payload_1,
                )
                assert res_1.status_code == 201
                body_1 = res_1.json()
                assert body_1["patente"] == patente_1
                assert body_1["vin"] == vin_1
                assert body_1["poliza"]["estado"] == "VIGENTE"
                assert body_1["oem_parts_count"] == len(PieceCode)
                assert body_1["oem_catalog_ready"] is True

                async with session_factory() as check_session:
                    await set_tenant_context(check_session, tenant_a_id)
                    oem_rows_count = int(
                        (
                            await check_session.execute(
                                select(func.count(CatalogoRepuestosVin.id)).where(
                                    CatalogoRepuestosVin.tenant_id == tenant_a_id,
                                    CatalogoRepuestosVin.vin_prefijo_wmi_vds == "9BWZZZ37",
                                )
                            )
                        ).scalar_one()
                    )
                    assert oem_rows_count == len(PieceCode)

                # Segundo vehículo con el mismo prefijo VIN 9BWZZZ37 -> 201 sin duplicar OEM
                res_2 = await client.post(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_a_token}"},
                    json={
                        **vehicle_payload_1,
                        "patente": patente_2,
                        "vin": vin_2,
                        "poliza": {
                            **vehicle_payload_1["poliza"],
                            "numero_poliza": poliza_2,
                        },
                    },
                )
                assert res_2.status_code == 201
                assert res_2.json()["oem_parts_count"] == len(PieceCode)

                # Conflictos 409 en Tenant A por VIN, patente y número de póliza
                dup_vin = await client.post(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_a_token}"},
                    json={
                        **vehicle_payload_1,
                        "patente": f"ZZ{suffix_a[:3].upper()}99",
                        "poliza": {
                            **vehicle_payload_1["poliza"],
                            "numero_poliza": f"POL-UNQ-{suffix_a}-1",
                        },
                    },
                )
                assert dup_vin.status_code == 409

                dup_patente = await client.post(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_a_token}"},
                    json={
                        **vehicle_payload_1,
                        "vin": "9BWZZZ377VT999999",
                        "poliza": {
                            **vehicle_payload_1["poliza"],
                            "numero_poliza": f"POL-UNQ-{suffix_a}-2",
                        },
                    },
                )
                assert dup_patente.status_code == 409

                dup_poliza = await client.post(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_a_token}"},
                    json={
                        **vehicle_payload_1,
                        "patente": f"YY{suffix_a[:3].upper()}88",
                        "vin": "9BWZZZ377VT888888",
                    },
                )
                assert dup_poliza.status_code == 409

                # Creación inmediata de siniestro con la patente recién dada de alta -> 201
                claim_res = await client.post(
                    "/v1/claims",
                    headers={"Authorization": f"Bearer {taller_a_token}"},
                    json={
                        "patente": patente_1,
                        "fecha_ocurrencia": (now - timedelta(hours=2)).isoformat(),
                        "relato_denuncia": "Impacto en paragolpes delantero tras maniobra.",
                    },
                )
                assert claim_res.status_code == 201
                assert claim_res.json()["vehiculo"]["patente"] == patente_1

                # Aislamiento multi-tenant RLS: Tenant B no ve vehículos de Tenant A
                list_b = await client.get(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_b_token}"},
                )
                assert list_b.status_code == 200
                assert list_b.json()["total"] == 0

                # Tenant B puede registrar la misma patente/VIN/póliza en su propio tenant
                create_b = await client.post(
                    "/v1/vehicles",
                    headers={"Authorization": f"Bearer {perito_b_token}"},
                    json=vehicle_payload_1,
                )
                assert create_b.status_code == 201
    finally:
        await _cleanup_test_tenant(session_factory, tenant_a_id)
        await _cleanup_test_tenant(session_factory, tenant_b_id)
        await engine.dispose()
