"""Pruebas de idempotencia, exactitud financiera, pgvector y API para el dataset seed."""

from __future__ import annotations

from decimal import Decimal

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload

from app.core.database import create_db_engine, create_session_factory, tenant_session
from app.core.security import verify_password
from app.main import create_app
from app.models import (
    BaremoCesvi,
    CatalogoRepuestosVin,
    DictamenPericialIA,
    FotoInspeccionPrevia,
    FotoSiniestro,
    LiquidacionOficial,
    Poliza,
    PresupuestoTaller,
    Siniestro,
    SiniestroEstado,
    Tenant,
    User,
    Vehiculo,
)
from app.seeds.seed_data import (
    CASE_1_ID,
    CASE_2_ID,
    CASE_3_ID,
    CASE_4_ID,
    DEMO_TENANT_ID,
    DEMO_USERS_CREDENTIALS,
    seed_demo_data,
)


async def test_seed_is_idempotent_and_populates_expected_counts() -> None:
    """Ejecutar seed_demo_data dos veces consecutivas no duplica ninguna entidad."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        first_run = await seed_demo_data(session_factory)
        second_run = await seed_demo_data(session_factory)

        assert first_run == second_run
        assert first_run["tenants"] == 1
        assert first_run["baremo_cesvi"] == 48
        assert first_run["catalogo_repuestos_vin"] == 36
        assert first_run["users"] >= 3
        assert first_run["siniestros"] >= 4

        async with tenant_session(session_factory, DEMO_TENANT_ID) as session:
            tenant = await session.get(Tenant, DEMO_TENANT_ID)
            assert tenant is not None
            assert tenant.slug == "visioperitaje-ar"

            users = (
                await session.execute(select(User).where(User.tenant_id == DEMO_TENANT_ID))
            ).scalars().all()
            assert len(users) >= 3
            users_by_email = {u.email: u for u in users}
            for cred in DEMO_USERS_CREDENTIALS:
                assert cred.email in users_by_email
                assert verify_password(cred.password, users_by_email[cred.email].password_hash)

            seeded_case_ids = set(
                (
                    await session.execute(
                        select(Siniestro.id).where(
                            Siniestro.tenant_id == DEMO_TENANT_ID,
                            Siniestro.id.in_((CASE_1_ID, CASE_2_ID, CASE_3_ID, CASE_4_ID)),
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert seeded_case_ids == {CASE_1_ID, CASE_2_ID, CASE_3_ID, CASE_4_ID}

            polizas_count = (
                await session.execute(
                    select(func.count())
                    .select_from(Poliza)
                    .where(Poliza.tenant_id == DEMO_TENANT_ID)
                )
            ).scalar_one()
            vehiculos_count = (
                await session.execute(
                    select(func.count())
                    .select_from(Vehiculo)
                    .where(Vehiculo.tenant_id == DEMO_TENANT_ID)
                )
            ).scalar_one()
            assert polizas_count >= 4
            assert vehiculos_count >= 4
    finally:
        await engine.dispose()


async def test_seed_canonical_cases_financials_preexistence_and_pgvector() -> None:
    """Valida exactitud al centavo de Wireframe 2, DT >= 80%, preexistencia y pgvector >= 0.88."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        await seed_demo_data(session_factory)

        async with tenant_session(session_factory, DEMO_TENANT_ID) as session:
            # Caso 1: #2026-088412 (Wireframe 2 exacto)
            c1 = (
                await session.execute(
                    select(Siniestro)
                    .options(
                        selectinload(Siniestro.presupuestos).selectinload(PresupuestoTaller.items),
                        selectinload(Siniestro.dictamenes_ia).selectinload(
                            DictamenPericialIA.detecciones
                        ),
                        selectinload(Siniestro.liquidacion_oficial),
                    )
                    .where(Siniestro.id == CASE_1_ID)
                )
            ).scalar_one()
            assert c1.numero_siniestro == "#2026-088412"
            assert len(c1.presupuestos) == 1
            presup_1 = c1.presupuestos[0]
            assert presup_1.total_presupuestado == Decimal("1420000.00")
            assert sum(item.subtotal_item_cotizado for item in presup_1.items) == Decimal(
                "1420000.00"
            )

            liq_1 = c1.liquidacion_oficial
            assert liq_1 is not None
            assert liq_1.total_baremo_cesvi == Decimal("340000.00")
            assert liq_1.ahorro_sobreprecio_detectado == Decimal("1080000.00")
            assert liq_1.monto_franquicia_aplicada == Decimal("120000.00")
            assert liq_1.monto_a_indemnizar_neto == Decimal("220000.00")

            # Comprobar que las 2 detecciones IA cruzan exactamente contra baremo_cesvi a $340.000
            baremo_total = Decimal("0.00")
            for det in c1.dictamenes_ia[0].detecciones:
                rule = (
                    await session.execute(
                        select(BaremoCesvi).where(
                            BaremoCesvi.codigo_pieza == det.codigo_pieza,
                            BaremoCesvi.severidad_dano == det.severidad_fisica,
                        )
                    )
                ).scalar_one()
                baremo_total += (
                    rule.horas_chapa_baremo * rule.tarifa_hora_chapa_ars
                    + rule.panos_pintura_baremo * rule.tarifa_pano_pintura_ars
                )
            assert baremo_total == Decimal("340000.00")

            # Caso 2: #2026-088415 (Destrucción Total >= 80%)
            c2 = (
                await session.execute(
                    select(Siniestro)
                    .options(
                        selectinload(Siniestro.liquidacion_oficial),
                        selectinload(Siniestro.vehiculo),
                        selectinload(Siniestro.dictamenes_ia).selectinload(
                            DictamenPericialIA.detecciones
                        ),
                    )
                    .where(Siniestro.id == CASE_2_ID)
                )
            ).scalar_one()
            assert c2.flag_destruccion_total is True
            assert c2.liquidacion_oficial is not None
            assert c2.liquidacion_oficial.es_destruccion_total is True
            assert c2.liquidacion_oficial.ratio_destruccion_total_pct >= Decimal("80.00")

            # Verificar que la suma real de baremo + OEM del caso 2 coincide con total_baremo_cesvi
            vin_prefix_c2 = c2.vehiculo.vin[:8]
            case2_computed = Decimal("0.00")
            for det in c2.dictamenes_ia[0].detecciones:
                rule = (
                    await session.execute(
                        select(BaremoCesvi).where(
                            BaremoCesvi.codigo_pieza == det.codigo_pieza,
                            BaremoCesvi.severidad_dano == det.severidad_fisica,
                        )
                    )
                ).scalar_one()
                oem = (
                    await session.execute(
                        select(CatalogoRepuestosVin).where(
                            CatalogoRepuestosVin.vin_prefijo_wmi_vds == vin_prefix_c2,
                            CatalogoRepuestosVin.codigo_pieza == det.codigo_pieza,
                        )
                    )
                ).scalar_one()
                case2_computed += (
                    rule.horas_chapa_baremo * rule.tarifa_hora_chapa_ars
                    + rule.panos_pintura_baremo * rule.tarifa_pano_pintura_ars
                    + oem.precio_lista_oem_ars
                )
            assert case2_computed == c2.liquidacion_oficial.total_baremo_cesvi

            # Caso 3: #2026-088419 (Preexistencia en inspección previa)
            c3 = (
                await session.execute(
                    select(Siniestro)
                    .options(
                        selectinload(Siniestro.dictamenes_ia).selectinload(
                            DictamenPericialIA.detecciones
                        ),
                        selectinload(Siniestro.vehiculo).selectinload(
                            Vehiculo.fotos_inspeccion_previa
                        ),
                    )
                    .where(Siniestro.id == CASE_3_ID)
                )
            ).scalar_one()
            prev_photos: list[FotoInspeccionPrevia] = c3.vehiculo.fotos_inspeccion_previa
            assert len(prev_photos) == 1
            assert prev_photos[0].danos_preexistentes_json[0]["piece_id"] == "PIEZA_PARAGOLPES_TRAS"
            preexisting_dets = [
                d for d in c3.dictamenes_ia[0].detecciones if d.presente_en_inspeccion_previa
            ]
            assert len(preexisting_dets) == 1
            assert preexisting_dets[0].codigo_pieza == "PIEZA_PARAGOLPES_TRAS"

            # Caso 4: #2026-088422 (Similitud coseno pgvector >= 0.88)
            c4 = await session.get(Siniestro, CASE_4_ID)
            assert c4 is not None
            assert c4.flag_sospecha_fraude is True
            assert c4.twin_claim_id == CASE_1_ID

            cosine_sim = (
                await session.execute(
                    text(
                        """
                        SELECT 1 - (f1.embedding_siglip_768 <=> f4.embedding_siglip_768)
                        FROM fotos_siniestro f1
                        JOIN fotos_siniestro f4 ON f4.siniestro_id = :c4_id
                        WHERE f1.siniestro_id = :c1_id
                        """
                    ),
                    {"c1_id": CASE_1_ID, "c4_id": CASE_4_ID},
                )
            ).scalar_one()
            assert cosine_sim >= 0.88

            # Confirmar que no existen liquidaciones fuera de los 4 casos en el tenant demo
            liq_count = (
                await session.execute(select(func.count()).select_from(LiquidacionOficial))
            ).scalar_one()
            foto_count = (
                await session.execute(select(func.count()).select_from(FotoSiniestro))
            ).scalar_one()
            assert liq_count == 4
            assert foto_count == 4
    finally:
        await engine.dispose()


async def test_api_lists_seeded_claims_with_rbac_isolation() -> None:
    """Login real + GET /v1/claims devuelve los 4 casos para perito/fraude y 2 para taller."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        await seed_demo_data(session_factory)
    finally:
        await engine.dispose()

    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Sin token -> 401
            unauth = await client.get("/v1/claims")
            assert unauth.status_code == 401

            # Perito -> 4 casos
            perito_login = await client.post(
                "/v1/auth/login",
                json={"email": "perito@visioperitaje.ar", "password": "Perito2026!"},
            )
            assert perito_login.status_code == 200
            perito_token = perito_login.json()["access_token"]

            claims_perito = await client.get(
                "/v1/claims",
                headers={"Authorization": f"Bearer {perito_token}"},
            )
            assert claims_perito.status_code == 200
            body_perito = claims_perito.json()
            assert body_perito["total"] == 4
            assert [item["numero_siniestro"] for item in body_perito["items"]] == [
                "#2026-088412",
                "#2026-088415",
                "#2026-088419",
                "#2026-088422",
            ]

            # Filtro por estado
            filtered = await client.get(
                "/v1/claims",
                params={"estado": SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value},
                headers={"Authorization": f"Bearer {perito_token}"},
            )
            assert filtered.status_code == 200
            assert filtered.json()["total"] == 1
            assert filtered.json()["items"][0]["numero_siniestro"] == "#2026-088422"

            # Gerente antifraude -> 4 casos
            fraude_login = await client.post(
                "/v1/auth/login",
                json={"email": "fraude@visioperitaje.ar", "password": "Fraude2026!"},
            )
            assert fraude_login.status_code == 200
            fraude_token = fraude_login.json()["access_token"]
            claims_fraude = await client.get(
                "/v1/claims",
                headers={"Authorization": f"Bearer {fraude_token}"},
            )
            assert claims_fraude.status_code == 200
            assert claims_fraude.json()["total"] == 4

            # Taller -> solo sus 2 casos propios
            taller_login = await client.post(
                "/v1/auth/login",
                json={"email": "taller@redhomologada.ar", "password": "Taller2026!"},
            )
            assert taller_login.status_code == 200
            taller_token = taller_login.json()["access_token"]
            claims_taller = await client.get(
                "/v1/claims",
                headers={"Authorization": f"Bearer {taller_token}"},
            )
            assert claims_taller.status_code == 200
            assert claims_taller.json()["total"] == 2
            assert [item["numero_siniestro"] for item in claims_taller.json()["items"]] == [
                "#2026-088412",
                "#2026-088415",
            ]
