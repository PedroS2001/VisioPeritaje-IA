"""Modelos ORM de catálogos determinísticos: Baremo CESVI y Repuestos OEM por VIN."""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TenantScopedMixin, TimestampMixin
from app.models.enums import PhysicalSeverity, PieceCode, TechnicalAction, enum_values_sql


class BaremoCesvi(TenantScopedMixin, TimestampMixin, Base):
    """Regla tabulada oficial de horas de chapa, paños de pintura y tarifas determinísticas."""

    __tablename__ = "baremo_cesvi"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "codigo_pieza",
            "severidad_dano",
            "version_baremo",
            name="uq_baremo_cesvi_tenant_pieza_sev_ver",
        ),
        CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="baremo_codigo_pieza_valido",
        ),
        CheckConstraint(
            f"severidad_dano IN {enum_values_sql(PhysicalSeverity)}",
            name="baremo_severidad_valida",
        ),
        CheckConstraint(
            f"accion_oficial IN {enum_values_sql(TechnicalAction)}",
            name="baremo_accion_valida",
        ),
        CheckConstraint("horas_chapa_baremo >= 0", name="baremo_horas_no_negativas"),
        CheckConstraint("panos_pintura_baremo >= 0", name="baremo_panos_no_negativos"),
        CheckConstraint("tarifa_hora_chapa_ars >= 0", name="baremo_tarifa_hora_no_negativa"),
        CheckConstraint("tarifa_pano_pintura_ars >= 0", name="baremo_tarifa_pano_no_negativa"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    codigo_pieza: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severidad_dano: Mapped[str] = mapped_column(String(64), nullable=False)
    accion_oficial: Mapped[str] = mapped_column(String(64), nullable=False)
    horas_chapa_baremo: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    panos_pintura_baremo: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tarifa_hora_chapa_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tarifa_pano_pintura_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    version_baremo: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="CESVI-AR-2026.1",
        server_default=text("'CESVI-AR-2026.1'"),
    )
    vigente: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class CatalogoRepuestosVin(TenantScopedMixin, TimestampMixin, Base):
    """Lista oficial de precios de repuestos OEM indexada por prefijo VIN (WMI+VDS) y pieza."""

    __tablename__ = "catalogo_repuestos_vin"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "vin_prefijo_wmi_vds",
            "codigo_pieza",
            name="uq_catalogo_vin_tenant_prefijo_pieza",
        ),
        CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="catalogo_vin_codigo_pieza_valido",
        ),
        CheckConstraint("anio >= 1950 AND anio <= 2100", name="catalogo_vin_anio_valido"),
        CheckConstraint("precio_lista_oem_ars >= 0", name="catalogo_vin_precio_no_negativo"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    vin_prefijo_wmi_vds: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    marca: Mapped[str] = mapped_column(String(64), nullable=False)
    modelo: Mapped[str] = mapped_column(String(80), nullable=False)
    anio: Mapped[int] = mapped_column(Integer, nullable=False)
    codigo_pieza: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    numero_parte_oem: Mapped[str] = mapped_column(String(64), nullable=False)
    descripcion_oem: Mapped[str] = mapped_column(String(200), nullable=False)
    precio_lista_oem_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    disponibilidad_stock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
