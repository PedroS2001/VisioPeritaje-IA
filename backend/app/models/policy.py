"""Modelos ORM de pólizas, vehículos asegurados e inspección previa de alta."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TenantScopedMixin, TimestampMixin
from app.models.enums import AnguloFoto, FranquiciaTipo, PolizaEstado, enum_values_sql

if TYPE_CHECKING:
    from app.models.claim import Siniestro


class Poliza(TenantScopedMixin, TimestampMixin, Base):
    """Póliza contractual automotor con suma asegurada y franquicia en NUMERIC(14,2)."""

    __tablename__ = "polizas"
    __table_args__ = (
        UniqueConstraint("tenant_id", "numero_poliza", name="uq_polizas_tenant_numero"),
        CheckConstraint(f"estado IN {enum_values_sql(PolizaEstado)}", name="poliza_estado_valido"),
        CheckConstraint(
            f"tipo_franquicia IN {enum_values_sql(FranquiciaTipo)}",
            name="poliza_franquicia_tipo_valido",
        ),
        CheckConstraint("suma_asegurada > 0", name="poliza_suma_positiva"),
        CheckConstraint("valor_franquicia >= 0", name="poliza_franquicia_no_negativa"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    numero_poliza: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    asegurado_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    asegurado_documento_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    estado: Mapped[str] = mapped_column(String(64), nullable=False, default=PolizaEstado.VIGENTE)
    cobertura_tipo: Mapped[str] = mapped_column(String(64), nullable=False)
    suma_asegurada: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tipo_franquicia: Mapped[str] = mapped_column(
        String(64), nullable=False, default=FranquiciaTipo.FIJA
    )
    valor_franquicia: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    vigencia_desde: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    vigencia_hasta: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    vehiculos: Mapped[list[Vehiculo]] = relationship(back_populates="poliza")


class Vehiculo(TenantScopedMixin, TimestampMixin, Base):
    """Unidad asegurada identificada por VIN y patente."""

    __tablename__ = "vehiculos"
    __table_args__ = (
        UniqueConstraint("tenant_id", "vin", name="uq_vehiculos_tenant_vin"),
        CheckConstraint("anio >= 1950 AND anio <= 2100", name="vehiculo_anio_valido"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    poliza_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("polizas.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    vin: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    patente: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    marca: Mapped[str] = mapped_column(String(64), nullable=False)
    modelo: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    anio: Mapped[int] = mapped_column(Integer, nullable=False)
    color: Mapped[str | None] = mapped_column(String(48), nullable=True)

    poliza: Mapped[Poliza] = relationship(back_populates="vehiculos")
    fotos_inspeccion_previa: Mapped[list[FotoInspeccionPrevia]] = relationship(
        back_populates="vehiculo", cascade="all, delete-orphan"
    )
    siniestros: Mapped[list[Siniestro]] = relationship(back_populates="vehiculo")


class FotoInspeccionPrevia(TenantScopedMixin, TimestampMixin, Base):
    """Evidencia visual tomada al alta de póliza para cotejo de preexistencias."""

    __tablename__ = "fotos_inspeccion_previa"
    __table_args__ = (
        CheckConstraint(
            f"angulo IN {enum_values_sql(AnguloFoto)}",
            name="foto_previa_angulo_valido",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    vehiculo_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("vehiculos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    angulo: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key_webp: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    observaciones_alta: Mapped[str | None] = mapped_column(Text, nullable=True)
    danos_preexistentes_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    tomada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    vehiculo: Mapped[Vehiculo] = relationship(back_populates="fotos_inspeccion_previa")
