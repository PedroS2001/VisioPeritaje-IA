"""Pruebas de contrato ORM ACID, frontera IA/Determinismo y contexto multi-tenant."""

from uuid import uuid4

import pytest
from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Float, Numeric, text
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION, REAL
from sqlalchemy.orm import configure_mappers

from app.core.database import (
    create_db_engine,
    create_session_factory,
    set_tenant_context,
    tenant_session,
)
from app.models import TENANT_SCOPED_TABLES, Base

EXPECTED_TABLES = {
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

FINANCIAL_NUMERIC_14_2_COLUMNS = {
    ("polizas", "suma_asegurada"),
    ("polizas", "valor_franquicia"),
    ("siniestros", "reserva_economica_acid"),
    ("presupuestos_taller", "total_presupuestado"),
    ("items_presupuesto_taller", "horas_chapa_cotizadas"),
    ("items_presupuesto_taller", "panos_pintura_cotizados"),
    ("items_presupuesto_taller", "costo_repuesto_cotizado"),
    ("items_presupuesto_taller", "costo_mano_obra_cotizado"),
    ("items_presupuesto_taller", "subtotal_item_cotizado"),
    ("baremo_cesvi", "horas_chapa_baremo"),
    ("baremo_cesvi", "panos_pintura_baremo"),
    ("baremo_cesvi", "tarifa_hora_chapa_ars"),
    ("baremo_cesvi", "tarifa_pano_pintura_ars"),
    ("catalogo_repuestos_vin", "precio_lista_oem_ars"),
    ("liquidaciones_oficiales", "total_presupuesto_taller"),
    ("liquidaciones_oficiales", "total_baremo_cesvi"),
    ("liquidaciones_oficiales", "ahorro_sobreprecio_detectado"),
    ("liquidaciones_oficiales", "monto_franquicia_aplicada"),
    ("liquidaciones_oficiales", "monto_a_indemnizar_neto"),
    ("liquidaciones_oficiales", "suma_asegurada_referencia"),
    ("liquidaciones_oficiales", "ratio_destruccion_total_pct"),
}

FORBIDDEN_MONETARY_TOKENS = (
    "precio",
    "monto",
    "importe",
    "franquicia",
    "horas_chapa",
    "panos_pintura",
    "subtotal",
    "tarifa",
    "indemniz",
    "reserva",
    "suma_asegurada",
)


def test_orm_metadata_has_expected_15_tables_and_valid_mappers() -> None:
    """Todas las 15 tablas ACID están registradas y sus relaciones compilan sin ambigüedad."""
    configure_mappers()
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES
    assert len(TENANT_SCOPED_TABLES) == 14
    assert set(TENANT_SCOPED_TABLES) == EXPECTED_TABLES - {"tenants"}


def test_no_float_columns_and_financial_fields_use_numeric_14_2() -> None:
    """Prohíbe tipos flotantes binarios en SQL y exige Numeric(14,2) en todo importe/baremo."""
    for table_name, table in Base.metadata.tables.items():
        for column in table.columns:
            assert not isinstance(column.type, (Float, REAL, DOUBLE_PRECISION)), (
                f"Columna {table_name}.{column.name} usa tipo float prohibido: {column.type}"
            )

    for table_name, col_name in FINANCIAL_NUMERIC_14_2_COLUMNS:
        column = Base.metadata.tables[table_name].columns[col_name]
        assert isinstance(column.type, Numeric), f"{table_name}.{col_name} debe ser Numeric"
        assert column.type.precision == 14
        assert column.type.scale == 2


def test_ai_tables_enforce_surgical_boundary_without_monetary_fields() -> None:
    """Las tablas del plano IA no almacenan precios, horas, paños ni montos de liquidación."""
    detecciones_cols = set(Base.metadata.tables["detecciones_pieza_ia"].columns.keys())
    dictamenes_cols = set(Base.metadata.tables["dictamenes_periciales_ia"].columns.keys())

    for col in detecciones_cols:
        assert not any(token in col for token in FORBIDDEN_MONETARY_TOKENS), (
            f"Columna monetaria/baremo prohibida en detecciones_pieza_ia: {col}"
        )

    for col in dictamenes_cols:
        if col == "telemetry_estimated_cost_usd":
            continue
        assert not any(token in col for token in FORBIDDEN_MONETARY_TOKENS), (
            f"Columna monetaria prohibida en dictamenes_periciales_ia: {col}"
        )


def test_foto_siniestro_has_vector_768_column() -> None:
    """FotoSiniestro define embedding_siglip_768 como pgvector Vector(768)."""
    embedding_col = Base.metadata.tables["fotos_siniestro"].columns["embedding_siglip_768"]
    assert isinstance(embedding_col.type, Vector)
    assert embedding_col.type.dim == 768


def test_tenant_isolation_fk_indexes_and_timezone_aware_timestamps() -> None:
    """Valida tenant_id obligatorio, índices en todas las FKs y timestamps con timezone."""
    for table_name in TENANT_SCOPED_TABLES:
        table = Base.metadata.tables[table_name]
        assert "tenant_id" in table.columns, f"Falta tenant_id en {table_name}"
        tenant_col = table.columns["tenant_id"]
        assert tenant_col.nullable is False
        assert any(fk.column.table.name == "tenants" for fk in tenant_col.foreign_keys)

    for table_name, table in Base.metadata.tables.items():
        indexed_leading_cols = {
            next(iter(idx.columns)).name for idx in table.indexes if len(idx.columns) > 0
        }
        for column in table.columns:
            if isinstance(column.type, DateTime):
                assert column.type.timezone is True, (
                    f"{table_name}.{column.name} debe usar DateTime(timezone=True)"
                )
            if column.foreign_keys:
                assert column.index is True or column.name in indexed_leading_cols, (
                    f"FK sin índice en {table_name}.{column.name}"
                )


async def test_set_tenant_context_rejects_invalid_uuid() -> None:
    """set_tenant_context rechaza cadenas no-UUID (incluyendo intentos de inyección SQL)."""

    class DummySession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("No debe ejecutar SQL con UUID inválido")

    with pytest.raises(ValueError):
        await set_tenant_context(DummySession(), "1234'; DROP TABLE siniestros; --")  # type: ignore[arg-type]


async def test_tenant_session_sets_local_guc_without_pool_leakage() -> None:
    """En PostgreSQL 16 real, set_config local aplica dentro de la tx y no contamina el pool."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    tenant_uuid = uuid4()

    try:
        async with tenant_session(session_factory, tenant_uuid) as session:
            current = (
                await session.execute(text("SELECT current_setting('app.tenant_id', true)"))
            ).scalar_one()
            assert current == str(tenant_uuid)

        async with session_factory() as clean_session:
            leaked = (
                await clean_session.execute(
                    text("SELECT NULLIF(current_setting('app.tenant_id', true), '')")
                )
            ).scalar_one()
            assert leaked is None
    finally:
        await engine.dispose()
