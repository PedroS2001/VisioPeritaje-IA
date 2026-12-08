"""Pruebas de integración de migración Alembic, índice pgvector HNSW y aislamiento RLS."""

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.main import create_app
from app.models import Base, FranquiciaTipo, Poliza, PolizaEstado, Tenant, User, UserRole

EXPECTED_15_TABLES = {
    "tenants",
    "users",
    "polizas",
    "vehiculos",
    "fotos_inspeccion_previa",
    "siniestros",
    "fotos_siniestro",
    "presupuestos_taller",
    "items_presupuesto_taller",
    "dictamenes_periciales_ia",
    "detecciones_pieza_ia",
    "baremo_cesvi",
    "catalogo_repuestos_vin",
    "liquidaciones_oficiales",
    "audit_logs",
}


async def test_pgvector_extension_and_schema_match_orm_metadata() -> None:
    """Valida extensión vector, las 15 tablas en Postgres y paridad 1:1 de columnas con ORM."""
    engine = create_db_engine()
    try:
        async with engine.connect() as conn:
            ext_exists = (
                await conn.execute(
                    text("SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'vector')")
                )
            ).scalar_one()
            assert ext_exists is True

            tables_rows = (
                await conn.execute(
                    text(
                        """
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                        """
                    )
                )
            ).scalars().all()
            db_tables = set(tables_rows)
            assert EXPECTED_15_TABLES.issubset(db_tables)
            assert "alembic_version" in db_tables

            cols_rows = (
                await conn.execute(
                    text(
                        """
                        SELECT table_name, column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                        """
                    )
                )
            ).all()

        db_columns_by_table: dict[str, set[str]] = {}
        for table_name, column_name in cols_rows:
            db_columns_by_table.setdefault(table_name, set()).add(column_name)

        for table_name in EXPECTED_15_TABLES:
            orm_cols = set(Base.metadata.tables[table_name].columns.keys())
            assert db_columns_by_table.get(table_name) == orm_cols, (
                f"Discrepancia de columnas en {table_name}"
            )
    finally:
        await engine.dispose()


async def test_hnsw_cosine_index_exists_on_fotos_siniestro() -> None:
    """Inspecciona pg_indexes confirmando índice HNSW coseno (m=16, ef_construction=64)."""
    engine = create_db_engine()
    try:
        async with engine.connect() as conn:
            indexdef = (
                await conn.execute(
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
        lowered = indexdef.lower()
        assert "using hnsw" in lowered
        assert "vector_cosine_ops" in lowered
        assert re.search(r"m\s*=\s*'?16'?", lowered)
        assert re.search(r"ef_construction\s*=\s*'?64'?", lowered)
    finally:
        await engine.dispose()


async def test_rls_enabled_forced_and_policies_created_on_all_15_tables() -> None:
    """Verifica ENABLE + FORCE ROW LEVEL SECURITY y política activa en las 15 tablas."""
    engine = create_db_engine()
    try:
        async with engine.connect() as conn:
            rls_rows = (
                await conn.execute(
                    text(
                        """
                        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'public' AND c.relkind = 'r'
                        """
                    )
                )
            ).all()
            rls_map = {name: (bool(enabled), bool(forced)) for name, enabled, forced in rls_rows}

            policy_tables = set(
                (
                    await conn.execute(
                        text(
                            """
                            SELECT DISTINCT tablename
                            FROM pg_policies
                            WHERE schemaname = 'public'
                            """
                        )
                    )
                )
                .scalars()
                .all()
            )

        for table_name in EXPECTED_15_TABLES:
            enabled, forced = rls_map[table_name]
            assert enabled is True, f"RLS no habilitado en {table_name}"
            assert forced is True, f"FORCE RLS no habilitado en {table_name}"
            assert table_name in policy_tables, f"Falta política RLS en {table_name}"
    finally:
        await engine.dispose()


async def test_rls_blocks_cross_tenant_reads_and_writes_for_non_superuser() -> None:
    """Valida aislamiento RLS real bajo un rol no-superuser (fail-closed, lectura y escritura)."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    role_name = "visio_rls_test_role"

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    user_a_id = uuid4()
    user_b_id = uuid4()
    poliza_a_id = uuid4()
    poliza_b_id = uuid4()
    user_a_email = f"rls-a-{tenant_a_id.hex[:8]}@visioperitaje.ar"
    user_b_email = f"rls-b-{tenant_b_id.hex[:8]}@visioperitaje.ar"
    now = datetime.now(UTC)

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
                    Tenant(id=tenant_a_id, slug=f"rls-a-{tenant_a_id.hex[:8]}", nombre="Tenant A"),
                    Tenant(id=tenant_b_id, slug=f"rls-b-{tenant_b_id.hex[:8]}", nombre="Tenant B"),
                    User(
                        id=user_a_id,
                        tenant_id=tenant_a_id,
                        email=user_a_email,
                        password_hash="hash_a",
                        nombre_completo="User A",
                        rol=UserRole.PERITO_AUDITOR,
                    ),
                    User(
                        id=user_b_id,
                        tenant_id=tenant_b_id,
                        email=user_b_email,
                        password_hash="hash_b",
                        nombre_completo="User B",
                        rol=UserRole.TALLER,
                    ),
                    Poliza(
                        id=poliza_a_id,
                        tenant_id=tenant_a_id,
                        numero_poliza=f"POL-RLS-A-{tenant_a_id.hex[:6]}",
                        asegurado_nombre="Asegurado A",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("10000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("120000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Poliza(
                        id=poliza_b_id,
                        tenant_id=tenant_b_id,
                        numero_poliza=f"POL-RLS-B-{tenant_b_id.hex[:6]}",
                        asegurado_nombre="Asegurado B",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("12000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("150000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                ]
            )

        # 1. Fail-closed sin contexto de tenant ni lookup de auth
        async with session_factory() as s_none, s_none.begin():
            await s_none.execute(text(f"SET LOCAL ROLE {role_name}"))
            polizas_count = (
                await s_none.execute(text("SELECT count(*) FROM polizas"))
            ).scalar_one()
            users_count = (
                await s_none.execute(text("SELECT count(*) FROM users"))
            ).scalar_one()
            tenants_count = (
                await s_none.execute(text("SELECT count(*) FROM tenants"))
            ).scalar_one()
            assert polizas_count == 0
            assert users_count == 0
            assert tenants_count == 0

        # 2. Lookup pre-auth acotado por app.auth_lookup_email (solo 1 usuario, 0 polizas)
        async with session_factory() as s_lookup, s_lookup.begin():
            await s_lookup.execute(text(f"SET LOCAL ROLE {role_name}"))
            await s_lookup.execute(
                text("SELECT set_config('app.auth_lookup_email', :email, true)"),
                {"email": user_a_email},
            )
            found_emails = (await s_lookup.execute(select(User.email))).scalars().all()
            polizas_count = (
                await s_lookup.execute(text("SELECT count(*) FROM polizas"))
            ).scalar_one()
            assert found_emails == [user_a_email]
            assert polizas_count == 0

        # 3. Contexto Tenant A lee únicamente sus propias filas
        async with session_factory() as s_a, s_a.begin():
            await s_a.execute(text(f"SET LOCAL ROLE {role_name}"))
            await set_tenant_context(s_a, tenant_a_id)
            polizas_a = (await s_a.execute(select(Poliza.id))).scalars().all()
            tenants_a = (await s_a.execute(select(Tenant.id))).scalars().all()
            assert polizas_a == [poliza_a_id]
            assert tenants_a == [tenant_a_id]

        # 4. Contexto Tenant A bloquea escritura hacia Tenant B (WITH CHECK)
        with pytest.raises(DBAPIError):
            async with session_factory() as s_cross, s_cross.begin():
                await s_cross.execute(text(f"SET LOCAL ROLE {role_name}"))
                await set_tenant_context(s_cross, tenant_a_id)
                s_cross.add(
                    Poliza(
                        id=uuid4(),
                        tenant_id=tenant_b_id,
                        numero_poliza="POL-INTRUSION",
                        asegurado_nombre="Intruso",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("5000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        vigencia_desde=now,
                        vigencia_hasta=now + timedelta(days=365),
                    )
                )
                await s_cross.flush()

        # 5. Contexto Tenant B lee únicamente sus propias filas
        async with session_factory() as s_b, s_b.begin():
            await s_b.execute(text(f"SET LOCAL ROLE {role_name}"))
            await set_tenant_context(s_b, tenant_b_id)
            polizas_b = (await s_b.execute(select(Poliza.id))).scalars().all()
            tenants_b = (await s_b.execute(select(Tenant.id))).scalars().all()
            assert polizas_b == [poliza_b_id]
            assert tenants_b == [tenant_b_id]
    finally:
        async with session_factory() as cleanup_session, cleanup_session.begin():
            await cleanup_session.execute(
                text("DELETE FROM polizas WHERE id IN (:pa, :pb)"),
                {"pa": poliza_a_id, "pb": poliza_b_id},
            )
            await cleanup_session.execute(
                text("DELETE FROM users WHERE id IN (:ua, :ub)"),
                {"ua": user_a_id, "ub": user_b_id},
            )
            await cleanup_session.execute(
                text("DELETE FROM tenants WHERE id IN (:ta, :tb)"),
                {"ta": tenant_a_id, "tb": tenant_b_id},
            )
            await cleanup_session.execute(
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
        await engine.dispose()


def test_health_reports_pgvector_installed_after_migration() -> None:
    """Tras correr la migración, GET /v1/health informa pgvector_extension_installed=true."""
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["pgvector_extension_installed"] is True
    assert body["postgres_pgvector"] is True
