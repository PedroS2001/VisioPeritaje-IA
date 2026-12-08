"""Esquema inicial ACID, extensión pgvector, índice HNSW y políticas RLS multi-tenant.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-08 16:17:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op
from app.models.enums import (
    AnguloFoto,
    FranquiciaTipo,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    PolizaEstado,
    SiniestroEstado,
    TechnicalAction,
    UserRole,
    VlmModelTier,
    enum_values_sql,
)

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_POLICY_TABLES: tuple[str, ...] = (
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
)

_ALL_TABLES_DROP_ORDER: tuple[str, ...] = (
    "audit_logs",
    "liquidaciones_oficiales",
    "catalogo_repuestos_vin",
    "baremo_cesvi",
    "detecciones_pieza_ia",
    "dictamenes_periciales_ia",
    "items_presupuesto_taller",
    "presupuestos_taller",
    "fotos_siniestro",
    "siniestros",
    "fotos_inspeccion_previa",
    "vehiculos",
    "polizas",
    "users",
    "tenants",
)


def upgrade() -> None:
    """Crea extensión pgvector, 15 tablas ACID, índice HNSW y políticas RLS."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "tenants",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("nombre", sa.String(length=160), nullable=False),
        sa.Column("activo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tenants"),
    )
    op.create_index("ix_tenants_slug", "tenants", ["slug"], unique=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("nombre_completo", sa.String(length=160), nullable=False),
        sa.Column("rol", sa.String(length=64), nullable=False),
        sa.Column("taller_codigo", sa.String(length=64), nullable=True),
        sa.Column("activo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(f"rol IN {enum_values_sql(UserRole)}", name="ck_users_user_rol_valido"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_users_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"], unique=False)
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_rol", "users", ["rol"], unique=False)

    op.create_table(
        "polizas",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("numero_poliza", sa.String(length=64), nullable=False),
        sa.Column("asegurado_nombre", sa.String(length=160), nullable=False),
        sa.Column("asegurado_documento_hash", sa.String(length=64), nullable=True),
        sa.Column("estado", sa.String(length=64), nullable=False),
        sa.Column("cobertura_tipo", sa.String(length=64), nullable=False),
        sa.Column("suma_asegurada", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("tipo_franquicia", sa.String(length=64), nullable=False),
        sa.Column("valor_franquicia", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("vigencia_desde", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vigencia_hasta", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"estado IN {enum_values_sql(PolizaEstado)}",
            name="ck_polizas_poliza_estado_valido",
        ),
        sa.CheckConstraint(
            f"tipo_franquicia IN {enum_values_sql(FranquiciaTipo)}",
            name="ck_polizas_poliza_franquicia_tipo_valido",
        ),
        sa.CheckConstraint("suma_asegurada > 0", name="ck_polizas_poliza_suma_positiva"),
        sa.CheckConstraint(
            "valor_franquicia >= 0",
            name="ck_polizas_poliza_franquicia_no_negativa",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_polizas_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_polizas"),
        sa.UniqueConstraint("tenant_id", "numero_poliza", name="uq_polizas_tenant_numero"),
    )
    op.create_index("ix_polizas_tenant_id", "polizas", ["tenant_id"], unique=False)
    op.create_index("ix_polizas_numero_poliza", "polizas", ["numero_poliza"], unique=False)

    op.create_table(
        "vehiculos",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("poliza_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vin", sa.String(length=32), nullable=False),
        sa.Column("patente", sa.String(length=24), nullable=False),
        sa.Column("marca", sa.String(length=64), nullable=False),
        sa.Column("modelo", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=80), nullable=True),
        sa.Column("anio", sa.Integer(), nullable=False),
        sa.Column("color", sa.String(length=48), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "anio >= 1950 AND anio <= 2100",
            name="ck_vehiculos_vehiculo_anio_valido",
        ),
        sa.ForeignKeyConstraint(
            ["poliza_id"],
            ["polizas.id"],
            name="fk_vehiculos_poliza_id_polizas",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_vehiculos_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vehiculos"),
        sa.UniqueConstraint("tenant_id", "vin", name="uq_vehiculos_tenant_vin"),
    )
    op.create_index("ix_vehiculos_tenant_id", "vehiculos", ["tenant_id"], unique=False)
    op.create_index("ix_vehiculos_poliza_id", "vehiculos", ["poliza_id"], unique=False)
    op.create_index("ix_vehiculos_vin", "vehiculos", ["vin"], unique=False)
    op.create_index("ix_vehiculos_patente", "vehiculos", ["patente"], unique=False)

    op.create_table(
        "fotos_inspeccion_previa",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vehiculo_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("angulo", sa.String(length=64), nullable=False),
        sa.Column("storage_key_webp", sa.String(length=512), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("observaciones_alta", sa.Text(), nullable=True),
        sa.Column(
            "danos_preexistentes_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("tomada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"angulo IN {enum_values_sql(AnguloFoto)}",
            name="ck_fotos_inspeccion_previa_foto_previa_angulo_valido",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_fotos_inspeccion_previa_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vehiculo_id"],
            ["vehiculos.id"],
            name="fk_fotos_inspeccion_previa_vehiculo_id_vehiculos",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_fotos_inspeccion_previa"),
    )
    op.create_index(
        "ix_fotos_inspeccion_previa_tenant_id",
        "fotos_inspeccion_previa",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_fotos_inspeccion_previa_vehiculo_id",
        "fotos_inspeccion_previa",
        ["vehiculo_id"],
        unique=False,
    )
    op.create_index(
        "ix_fotos_inspeccion_previa_sha256_hash",
        "fotos_inspeccion_previa",
        ["sha256_hash"],
        unique=False,
    )

    op.create_table(
        "siniestros",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vehiculo_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("creado_por_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("numero_siniestro", sa.String(length=64), nullable=False),
        sa.Column("estado", sa.String(length=64), nullable=False),
        sa.Column("fecha_ocurrencia", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fecha_denuncia", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sla_vencimiento_art56", sa.DateTime(timezone=True), nullable=False),
        sa.Column("relato_denuncia", sa.Text(), nullable=False),
        sa.Column("ubicacion_lat", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column("ubicacion_lon", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column(
            "reserva_economica_acid",
            sa.Numeric(precision=14, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "flag_sospecha_fraude",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "flag_destruccion_total",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "flag_alerta_exif",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "flag_requiere_fosa_mecanica",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("twin_claim_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"estado IN {enum_values_sql(SiniestroEstado)}",
            name="ck_siniestros_siniestro_estado_valido",
        ),
        sa.CheckConstraint(
            "reserva_economica_acid >= 0",
            name="ck_siniestros_siniestro_reserva_no_negativa",
        ),
        sa.ForeignKeyConstraint(
            ["creado_por_user_id"],
            ["users.id"],
            name="fk_siniestros_creado_por_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_siniestros_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["twin_claim_id"],
            ["siniestros.id"],
            name="fk_siniestros_twin_claim_id_siniestros",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["vehiculo_id"],
            ["vehiculos.id"],
            name="fk_siniestros_vehiculo_id_vehiculos",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_siniestros"),
        sa.UniqueConstraint("tenant_id", "numero_siniestro", name="uq_siniestros_tenant_numero"),
    )
    op.create_index("ix_siniestros_tenant_id", "siniestros", ["tenant_id"], unique=False)
    op.create_index("ix_siniestros_vehiculo_id", "siniestros", ["vehiculo_id"], unique=False)
    op.create_index(
        "ix_siniestros_creado_por_user_id",
        "siniestros",
        ["creado_por_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_siniestros_numero_siniestro",
        "siniestros",
        ["numero_siniestro"],
        unique=False,
    )
    op.create_index("ix_siniestros_estado", "siniestros", ["estado"], unique=False)
    op.create_index(
        "ix_siniestros_flag_sospecha_fraude",
        "siniestros",
        ["flag_sospecha_fraude"],
        unique=False,
    )
    op.create_index("ix_siniestros_twin_claim_id", "siniestros", ["twin_claim_id"], unique=False)

    op.create_table(
        "fotos_siniestro",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("siniestro_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("angulo", sa.String(length=64), nullable=False),
        sa.Column("s3_key_raw", sa.String(length=512), nullable=False),
        sa.Column("s3_key_webp_1024", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("tamano_bytes_raw", sa.BigInteger(), nullable=False),
        sa.Column("tamano_bytes_webp", sa.BigInteger(), nullable=False),
        sa.Column("sha256_raw", sa.String(length=64), nullable=False),
        sa.Column("server_timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("varianza_laplaciano", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("brillo_medio", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column("ela_score", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column(
            "validacion_forense_ok",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("alerta_exif", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("alerta_ela", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("exif_fecha_captura", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exif_lat", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column("exif_lon", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column(
            "exif_metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "pii_rostros_difuminados",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("embedding_siglip_768", Vector(768), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"angulo IN {enum_values_sql(AnguloFoto)}",
            name="ck_fotos_siniestro_foto_siniestro_angulo_valido",
        ),
        sa.CheckConstraint(
            "tamano_bytes_raw > 0",
            name="ck_fotos_siniestro_foto_raw_tamano_positivo",
        ),
        sa.CheckConstraint(
            "tamano_bytes_webp > 0",
            name="ck_fotos_siniestro_foto_webp_tamano_positivo",
        ),
        sa.CheckConstraint(
            "pii_rostros_difuminados >= 0",
            name="ck_fotos_siniestro_foto_pii_rostros_no_negativo",
        ),
        sa.ForeignKeyConstraint(
            ["siniestro_id"],
            ["siniestros.id"],
            name="fk_fotos_siniestro_siniestro_id_siniestros",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_fotos_siniestro_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_fotos_siniestro"),
    )
    op.create_index("ix_fotos_siniestro_tenant_id", "fotos_siniestro", ["tenant_id"], unique=False)
    op.create_index(
        "ix_fotos_siniestro_siniestro_id",
        "fotos_siniestro",
        ["siniestro_id"],
        unique=False,
    )
    op.create_index(
        "ix_fotos_siniestro_sha256_raw",
        "fotos_siniestro",
        ["sha256_raw"],
        unique=False,
    )
    op.execute(
        """
        CREATE INDEX ix_fotos_siniestro_embedding_siglip_768_hnsw
        ON fotos_siniestro
        USING hnsw (embedding_siglip_768 vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
        """
    )

    op.create_table(
        "presupuestos_taller",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("siniestro_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("taller_nombre", sa.String(length=160), nullable=False),
        sa.Column("taller_cuit", sa.String(length=32), nullable=True),
        sa.Column("numero_presupuesto", sa.String(length=64), nullable=False),
        sa.Column("moneda", sa.String(length=3), server_default=sa.text("'ARS'"), nullable=False),
        sa.Column("total_presupuestado", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("observaciones_taller", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "total_presupuestado >= 0",
            name="ck_presupuestos_taller_presupuesto_total_no_negativo",
        ),
        sa.ForeignKeyConstraint(
            ["siniestro_id"],
            ["siniestros.id"],
            name="fk_presupuestos_taller_siniestro_id_siniestros",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_presupuestos_taller_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_presupuestos_taller"),
    )
    op.create_index(
        "ix_presupuestos_taller_tenant_id",
        "presupuestos_taller",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_presupuestos_taller_siniestro_id",
        "presupuestos_taller",
        ["siniestro_id"],
        unique=False,
    )

    op.create_table(
        "items_presupuesto_taller",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("presupuesto_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("codigo_pieza", sa.String(length=64), nullable=False),
        sa.Column("descripcion_taller", sa.String(length=240), nullable=False),
        sa.Column("accion_cotizada", sa.String(length=64), nullable=False),
        sa.Column("horas_chapa_cotizadas", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("panos_pintura_cotizados", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("costo_repuesto_cotizado", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("costo_mano_obra_cotizado", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("subtotal_item_cotizado", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="ck_items_presupuesto_taller_item_presupuesto_pieza_valida",
        ),
        sa.CheckConstraint(
            f"accion_cotizada IN {enum_values_sql(TechnicalAction)}",
            name="ck_items_presupuesto_taller_item_presupuesto_accion_valida",
        ),
        sa.CheckConstraint(
            "horas_chapa_cotizadas >= 0",
            name="ck_items_presupuesto_taller_item_horas_no_negativas",
        ),
        sa.CheckConstraint(
            "panos_pintura_cotizados >= 0",
            name="ck_items_presupuesto_taller_item_panos_no_negativos",
        ),
        sa.CheckConstraint(
            "costo_repuesto_cotizado >= 0",
            name="ck_items_presupuesto_taller_item_repuesto_no_negativo",
        ),
        sa.CheckConstraint(
            "costo_mano_obra_cotizado >= 0",
            name="ck_items_presupuesto_taller_item_mano_obra_no_negativa",
        ),
        sa.CheckConstraint(
            "subtotal_item_cotizado >= 0",
            name="ck_items_presupuesto_taller_item_subtotal_no_negativo",
        ),
        sa.ForeignKeyConstraint(
            ["presupuesto_id"],
            ["presupuestos_taller.id"],
            name="fk_items_presupuesto_taller_presupuesto_id_presupuestos_taller",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_items_presupuesto_taller_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_items_presupuesto_taller"),
    )
    op.create_index(
        "ix_items_presupuesto_taller_tenant_id",
        "items_presupuesto_taller",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_items_presupuesto_taller_presupuesto_id",
        "items_presupuesto_taller",
        ["presupuesto_id"],
        unique=False,
    )
    op.create_index(
        "ix_items_presupuesto_taller_codigo_pieza",
        "items_presupuesto_taller",
        ["codigo_pieza"],
        unique=False,
    )

    op.create_table(
        "dictamenes_periciales_ia",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("siniestro_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vlm_backend", sa.String(length=32), nullable=False),
        sa.Column("vlm_model_tier", sa.String(length=64), nullable=False),
        sa.Column("vlm_model_name", sa.String(length=128), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column(
            "telemetry_estimated_cost_usd",
            sa.Numeric(precision=12, scale=6),
            nullable=False,
        ),
        sa.Column("max_cosine_similarity", sa.Numeric(precision=6, scale=4), nullable=False),
        sa.Column(
            "duplicate_detected",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("twin_claim_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "raw_structured_response_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"vlm_model_tier IN {enum_values_sql(VlmModelTier)}",
            name="ck_dictamenes_periciales_ia_dictamen_vlm_tier_valido",
        ),
        sa.CheckConstraint(
            "latency_ms >= 0",
            name="ck_dictamenes_periciales_ia_dictamen_latency_no_negativa",
        ),
        sa.CheckConstraint(
            "prompt_tokens >= 0",
            name="ck_dictamenes_periciales_ia_dictamen_prompt_tokens_no_negativos",
        ),
        sa.CheckConstraint(
            "completion_tokens >= 0",
            name="ck_dictamenes_completion_tokens_non_neg",
        ),
        sa.CheckConstraint(
            "total_tokens >= 0",
            name="ck_dictamenes_periciales_ia_dictamen_total_tokens_no_negativos",
        ),
        sa.CheckConstraint(
            "telemetry_estimated_cost_usd >= 0",
            name="ck_dictamenes_periciales_ia_dictamen_cost_usd_no_negativo",
        ),
        sa.CheckConstraint(
            "max_cosine_similarity >= 0 AND max_cosine_similarity <= 1",
            name="ck_dictamenes_periciales_ia_dictamen_cosine_en_rango",
        ),
        sa.ForeignKeyConstraint(
            ["siniestro_id"],
            ["siniestros.id"],
            name="fk_dictamenes_periciales_ia_siniestro_id_siniestros",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_dictamenes_periciales_ia_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["twin_claim_id"],
            ["siniestros.id"],
            name="fk_dictamenes_periciales_ia_twin_claim_id_siniestros",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dictamenes_periciales_ia"),
    )
    op.create_index(
        "ix_dictamenes_periciales_ia_tenant_id",
        "dictamenes_periciales_ia",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_dictamenes_periciales_ia_siniestro_id",
        "dictamenes_periciales_ia",
        ["siniestro_id"],
        unique=False,
    )
    op.create_index(
        "ix_dictamenes_periciales_ia_twin_claim_id",
        "dictamenes_periciales_ia",
        ["twin_claim_id"],
        unique=False,
    )

    op.create_table(
        "detecciones_pieza_ia",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dictamen_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("foto_siniestro_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("codigo_pieza", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("severidad_fisica", sa.String(length=64), nullable=False),
        sa.Column("accion_tecnica_prescrita", sa.String(length=64), nullable=False),
        sa.Column(
            "requiere_reemplazo",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "bounding_box_normalized",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "presente_en_inspeccion_previa",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("confianza_perceptual", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("notas_fisicas", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="ck_detecciones_pieza_ia_deteccion_codigo_pieza_valido",
        ),
        sa.CheckConstraint(
            f"severidad_fisica IN {enum_values_sql(PhysicalSeverity)}",
            name="ck_detecciones_pieza_ia_deteccion_severidad_valida",
        ),
        sa.CheckConstraint(
            f"accion_tecnica_prescrita IN {enum_values_sql(TechnicalAction)}",
            name="ck_detecciones_pieza_ia_deteccion_accion_valida",
        ),
        sa.ForeignKeyConstraint(
            ["dictamen_id"],
            ["dictamenes_periciales_ia.id"],
            name="fk_detecciones_pieza_ia_dictamen_id_dictamenes_periciales_ia",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["foto_siniestro_id"],
            ["fotos_siniestro.id"],
            name="fk_detecciones_pieza_ia_foto_siniestro_id_fotos_siniestro",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_detecciones_pieza_ia_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_detecciones_pieza_ia"),
    )
    op.create_index(
        "ix_detecciones_pieza_ia_tenant_id",
        "detecciones_pieza_ia",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_detecciones_pieza_ia_dictamen_id",
        "detecciones_pieza_ia",
        ["dictamen_id"],
        unique=False,
    )
    op.create_index(
        "ix_detecciones_pieza_ia_foto_siniestro_id",
        "detecciones_pieza_ia",
        ["foto_siniestro_id"],
        unique=False,
    )
    op.create_index(
        "ix_detecciones_pieza_ia_codigo_pieza",
        "detecciones_pieza_ia",
        ["codigo_pieza"],
        unique=False,
    )

    op.create_table(
        "baremo_cesvi",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("codigo_pieza", sa.String(length=64), nullable=False),
        sa.Column("severidad_dano", sa.String(length=64), nullable=False),
        sa.Column("accion_oficial", sa.String(length=64), nullable=False),
        sa.Column("horas_chapa_baremo", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("panos_pintura_baremo", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("tarifa_hora_chapa_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("tarifa_pano_pintura_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "version_baremo",
            sa.String(length=32),
            server_default=sa.text("'CESVI-AR-2026.1'"),
            nullable=False,
        ),
        sa.Column("vigente", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="ck_baremo_cesvi_baremo_codigo_pieza_valido",
        ),
        sa.CheckConstraint(
            f"severidad_dano IN {enum_values_sql(PhysicalSeverity)}",
            name="ck_baremo_cesvi_baremo_severidad_valida",
        ),
        sa.CheckConstraint(
            f"accion_oficial IN {enum_values_sql(TechnicalAction)}",
            name="ck_baremo_cesvi_baremo_accion_valida",
        ),
        sa.CheckConstraint(
            "horas_chapa_baremo >= 0",
            name="ck_baremo_cesvi_baremo_horas_no_negativas",
        ),
        sa.CheckConstraint(
            "panos_pintura_baremo >= 0",
            name="ck_baremo_cesvi_baremo_panos_no_negativos",
        ),
        sa.CheckConstraint(
            "tarifa_hora_chapa_ars >= 0",
            name="ck_baremo_cesvi_baremo_tarifa_hora_no_negativa",
        ),
        sa.CheckConstraint(
            "tarifa_pano_pintura_ars >= 0",
            name="ck_baremo_cesvi_baremo_tarifa_pano_no_negativa",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_baremo_cesvi_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_baremo_cesvi"),
        sa.UniqueConstraint(
            "tenant_id",
            "codigo_pieza",
            "severidad_dano",
            "version_baremo",
            name="uq_baremo_cesvi_tenant_pieza_sev_ver",
        ),
    )
    op.create_index("ix_baremo_cesvi_tenant_id", "baremo_cesvi", ["tenant_id"], unique=False)
    op.create_index("ix_baremo_cesvi_codigo_pieza", "baremo_cesvi", ["codigo_pieza"], unique=False)

    op.create_table(
        "catalogo_repuestos_vin",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vin_prefijo_wmi_vds", sa.String(length=16), nullable=False),
        sa.Column("marca", sa.String(length=64), nullable=False),
        sa.Column("modelo", sa.String(length=80), nullable=False),
        sa.Column("anio", sa.Integer(), nullable=False),
        sa.Column("codigo_pieza", sa.String(length=64), nullable=False),
        sa.Column("numero_parte_oem", sa.String(length=64), nullable=False),
        sa.Column("descripcion_oem", sa.String(length=200), nullable=False),
        sa.Column("precio_lista_oem_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "disponibilidad_stock",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="ck_catalogo_repuestos_vin_catalogo_vin_codigo_pieza_valido",
        ),
        sa.CheckConstraint(
            "anio >= 1950 AND anio <= 2100",
            name="ck_catalogo_repuestos_vin_catalogo_vin_anio_valido",
        ),
        sa.CheckConstraint(
            "precio_lista_oem_ars >= 0",
            name="ck_catalogo_repuestos_vin_catalogo_vin_precio_no_negativo",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_catalogo_repuestos_vin_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_catalogo_repuestos_vin"),
        sa.UniqueConstraint(
            "tenant_id",
            "vin_prefijo_wmi_vds",
            "codigo_pieza",
            name="uq_catalogo_vin_tenant_prefijo_pieza",
        ),
    )
    op.create_index(
        "ix_catalogo_repuestos_vin_tenant_id",
        "catalogo_repuestos_vin",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_catalogo_repuestos_vin_vin_prefijo_wmi_vds",
        "catalogo_repuestos_vin",
        ["vin_prefijo_wmi_vds"],
        unique=False,
    )
    op.create_index(
        "ix_catalogo_repuestos_vin_codigo_pieza",
        "catalogo_repuestos_vin",
        ["codigo_pieza"],
        unique=False,
    )

    op.create_table(
        "liquidaciones_oficiales",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("siniestro_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dictamen_ia_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("presupuesto_taller_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("estado", sa.String(length=64), nullable=False),
        sa.Column("total_presupuesto_taller", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_baremo_cesvi", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "ahorro_sobreprecio_detectado",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
        ),
        sa.Column("monto_franquicia_aplicada", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("monto_a_indemnizar_neto", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("suma_asegurada_referencia", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("ratio_destruccion_total_pct", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "es_destruccion_total",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "bloqueada_por_fraude",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "desglose_auditoria_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("aprobado_por_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("aprobado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("erp_payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"estado IN {enum_values_sql(LiquidacionEstado)}",
            name="ck_liquidaciones_oficiales_liquidacion_estado_valido",
        ),
        sa.CheckConstraint(
            "total_presupuesto_taller >= 0",
            name="ck_liquidaciones_oficiales_liq_presupuesto_no_negativo",
        ),
        sa.CheckConstraint(
            "total_baremo_cesvi >= 0",
            name="ck_liquidaciones_oficiales_liq_baremo_no_negativo",
        ),
        sa.CheckConstraint(
            "monto_franquicia_aplicada >= 0",
            name="ck_liquidaciones_oficiales_liq_franquicia_no_negativa",
        ),
        sa.CheckConstraint(
            "monto_a_indemnizar_neto >= 0",
            name="ck_liquidaciones_oficiales_liq_neto_no_negativo",
        ),
        sa.CheckConstraint(
            "suma_asegurada_referencia > 0",
            name="ck_liquidaciones_oficiales_liq_suma_asegurada_positiva",
        ),
        sa.CheckConstraint(
            "ratio_destruccion_total_pct >= 0",
            name="ck_liquidaciones_oficiales_liq_ratio_dt_no_negativo",
        ),
        sa.ForeignKeyConstraint(
            ["aprobado_por_user_id"],
            ["users.id"],
            name="fk_liquidaciones_oficiales_aprobado_por_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["dictamen_ia_id"],
            ["dictamenes_periciales_ia.id"],
            name="fk_liquidaciones_dictamen_ia_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["presupuesto_taller_id"],
            ["presupuestos_taller.id"],
            name="fk_liquidaciones_presupuesto_taller_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["siniestro_id"],
            ["siniestros.id"],
            name="fk_liquidaciones_oficiales_siniestro_id_siniestros",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_liquidaciones_oficiales_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_liquidaciones_oficiales"),
    )
    op.create_index(
        "ix_liquidaciones_oficiales_tenant_id",
        "liquidaciones_oficiales",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_liquidaciones_oficiales_siniestro_id",
        "liquidaciones_oficiales",
        ["siniestro_id"],
        unique=True,
    )
    op.create_index(
        "ix_liquidaciones_oficiales_dictamen_ia_id",
        "liquidaciones_oficiales",
        ["dictamen_ia_id"],
        unique=False,
    )
    op.create_index(
        "ix_liquidaciones_oficiales_presupuesto_taller_id",
        "liquidaciones_oficiales",
        ["presupuesto_taller_id"],
        unique=False,
    )
    op.create_index(
        "ix_liquidaciones_oficiales_estado",
        "liquidaciones_oficiales",
        ["estado"],
        unique=False,
    )
    op.create_index(
        "ix_liquidaciones_oficiales_aprobado_por_user_id",
        "liquidaciones_oficiales",
        ["aprobado_por_user_id"],
        unique=False,
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("siniestro_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entidad", sa.String(length=80), nullable=False),
        sa.Column("entidad_id", sa.String(length=64), nullable=False),
        sa.Column("accion", sa.String(length=80), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.Column(
            "valores_anteriores_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("valores_nuevos_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("ip_origen", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["siniestro_id"],
            ["siniestros.id"],
            name="fk_audit_logs_siniestro_id_siniestros",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_audit_logs_tenant_id_tenants",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_audit_logs_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index("ix_audit_logs_tenant_id", "audit_logs", ["tenant_id"], unique=False)
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"], unique=False)
    op.create_index("ix_audit_logs_siniestro_id", "audit_logs", ["siniestro_id"], unique=False)
    op.create_index("ix_audit_logs_entidad_id", "audit_logs", ["entidad_id"], unique=False)
    op.create_index("ix_audit_logs_request_id", "audit_logs", ["request_id"], unique=False)
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"], unique=False)

    # Row-Level Security (RLS) optimizado con InitPlan (SELECT current_setting(...))
    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenants FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_tenants_isolation ON tenants
          FOR ALL
          USING (id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid))
          WITH CHECK (id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid))
        """
    )

    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_users_tenant_isolation ON users
          FOR ALL
          USING (
            tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            OR (
              (SELECT NULLIF(current_setting('app.tenant_id', true), '')) IS NULL
              AND lower(email) = lower(
                (SELECT NULLIF(current_setting('app.auth_lookup_email', true), ''))
              )
            )
          )
          WITH CHECK (
            tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)
          )
        """
    )

    for table_name in _TENANT_POLICY_TABLES:
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY rls_{table_name}_tenant_isolation ON {table_name}
              FOR ALL
              USING (
                tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)
              )
              WITH CHECK (
                tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)
              )
            """
        )


def downgrade() -> None:
    """Revierte políticas RLS, índice HNSW y las 15 tablas ACID."""
    for table_name in _TENANT_POLICY_TABLES:
        op.execute(f"DROP POLICY IF EXISTS rls_{table_name}_tenant_isolation ON {table_name}")
        op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")

    op.execute("DROP POLICY IF EXISTS rls_users_tenant_isolation ON users")
    op.execute("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")

    op.execute("DROP POLICY IF EXISTS rls_tenants_isolation ON tenants")
    op.execute("ALTER TABLE tenants NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenants DISABLE ROW LEVEL SECURITY")

    op.execute("DROP INDEX IF EXISTS ix_fotos_siniestro_embedding_siglip_768_hnsw")

    for table_name in _ALL_TABLES_DROP_ORDER:
        op.drop_table(table_name)
