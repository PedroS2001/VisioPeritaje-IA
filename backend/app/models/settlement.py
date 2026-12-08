"""Modelos ORM de liquidación oficial ACID y auditoría inmutable (AuditLog)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TenantScopedMixin, TimestampMixin
from app.models.enums import LiquidacionEstado, enum_values_sql

if TYPE_CHECKING:
    from app.models.claim import Siniestro


class LiquidacionOficial(TenantScopedMixin, TimestampMixin, Base):
    """Asiento determinístico final de indemnización, ahorro, franquicia y DT 80%."""

    __tablename__ = "liquidaciones_oficiales"
    __table_args__ = (
        CheckConstraint(
            f"estado IN {enum_values_sql(LiquidacionEstado)}",
            name="liquidacion_estado_valido",
        ),
        CheckConstraint("total_presupuesto_taller >= 0", name="liq_presupuesto_no_negativo"),
        CheckConstraint("total_baremo_cesvi >= 0", name="liq_baremo_no_negativo"),
        CheckConstraint("monto_franquicia_aplicada >= 0", name="liq_franquicia_no_negativa"),
        CheckConstraint("monto_a_indemnizar_neto >= 0", name="liq_neto_no_negativo"),
        CheckConstraint("suma_asegurada_referencia > 0", name="liq_suma_asegurada_positiva"),
        CheckConstraint("ratio_destruccion_total_pct >= 0", name="liq_ratio_dt_no_negativo"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    siniestro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    dictamen_ia_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dictamenes_periciales_ia.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    presupuesto_taller_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("presupuestos_taller.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    estado: Mapped[str] = mapped_column(
        String(64), nullable=False, default=LiquidacionEstado.BORRADOR, index=True
    )
    total_presupuesto_taller: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_baremo_cesvi: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    ahorro_sobreprecio_detectado: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    monto_franquicia_aplicada: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    monto_a_indemnizar_neto: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    suma_asegurada_referencia: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    ratio_destruccion_total_pct: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    es_destruccion_total: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    bloqueada_por_fraude: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    desglose_auditoria_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    aprobado_por_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    aprobado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erp_payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    siniestro: Mapped[Siniestro] = relationship(back_populates="liquidacion_oficial")


class AuditLog(TenantScopedMixin, Base):
    """Bitácora inmutable append-only de cambios humanos, ajustes manuales y sign-off."""

    __tablename__ = "audit_logs"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    siniestro_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    entidad: Mapped[str] = mapped_column(String(80), nullable=False)
    entidad_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    accion: Mapped[str] = mapped_column(String(80), nullable=False)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    valores_anteriores_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    valores_nuevos_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ip_origen: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
