"""Modelos ORM de siniestros, evidencia forense (Vector 768) y presupuestos de taller."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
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
from app.models.enums import (
    AnguloFoto,
    PieceCode,
    SiniestroEstado,
    TechnicalAction,
    enum_values_sql,
)

if TYPE_CHECKING:
    from app.models.ai_assessment import DictamenPericialIA
    from app.models.identity import User
    from app.models.policy import Vehiculo
    from app.models.settlement import LiquidacionOficial


class Siniestro(TenantScopedMixin, TimestampMixin, Base):
    """Expediente principal de siniestro automotor con reservas y flags de control."""

    __tablename__ = "siniestros"
    __table_args__ = (
        UniqueConstraint("tenant_id", "numero_siniestro", name="uq_siniestros_tenant_numero"),
        CheckConstraint(
            f"estado IN {enum_values_sql(SiniestroEstado)}",
            name="siniestro_estado_valido",
        ),
        CheckConstraint(
            "reserva_economica_acid >= 0",
            name="siniestro_reserva_no_negativa",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    vehiculo_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("vehiculos.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    creado_por_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    numero_siniestro: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    estado: Mapped[str] = mapped_column(
        String(64), nullable=False, default=SiniestroEstado.BORRADOR, index=True
    )
    fecha_ocurrencia: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fecha_denuncia: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sla_vencimiento_art56: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    relato_denuncia: Mapped[str] = mapped_column(Text, nullable=False)
    ubicacion_lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    ubicacion_lon: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    reserva_economica_acid: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    flag_sospecha_fraude: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"), index=True
    )
    flag_destruccion_total: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    flag_alerta_exif: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    flag_requiere_fosa_mecanica: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    twin_claim_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    vehiculo: Mapped[Vehiculo] = relationship(back_populates="siniestros")
    creado_por_user: Mapped[User | None] = relationship(
        back_populates="siniestros_creados",
        foreign_keys=[creado_por_user_id],
    )
    twin_claim: Mapped[Siniestro | None] = relationship(
        remote_side="Siniestro.id",
        foreign_keys=[twin_claim_id],
    )
    fotos: Mapped[list[FotoSiniestro]] = relationship(
        back_populates="siniestro", cascade="all, delete-orphan"
    )
    presupuestos: Mapped[list[PresupuestoTaller]] = relationship(
        back_populates="siniestro", cascade="all, delete-orphan"
    )
    dictamenes_ia: Mapped[list[DictamenPericialIA]] = relationship(
        back_populates="siniestro",
        foreign_keys="DictamenPericialIA.siniestro_id",
        cascade="all, delete-orphan",
    )
    liquidacion_oficial: Mapped[LiquidacionOficial | None] = relationship(
        back_populates="siniestro",
        uselist=False,
        cascade="all, delete-orphan",
    )


class FotoSiniestro(TenantScopedMixin, TimestampMixin, Base):
    """Fotografía pericial validada por CPU forense con embedding SigLIP de 768 dimensiones."""

    __tablename__ = "fotos_siniestro"
    __table_args__ = (
        CheckConstraint(
            f"angulo IN {enum_values_sql(AnguloFoto)}",
            name="foto_siniestro_angulo_valido",
        ),
        CheckConstraint("tamano_bytes_raw > 0", name="foto_raw_tamano_positivo"),
        CheckConstraint("tamano_bytes_webp > 0", name="foto_webp_tamano_positivo"),
        CheckConstraint("pii_rostros_difuminados >= 0", name="foto_pii_rostros_no_negativo"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    siniestro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    angulo: Mapped[str] = mapped_column(String(64), nullable=False)
    s3_key_raw: Mapped[str] = mapped_column(String(512), nullable=False)
    s3_key_webp_1024: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    tamano_bytes_raw: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tamano_bytes_webp: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_raw: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    server_timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    varianza_laplaciano: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    brillo_medio: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    ela_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    validacion_forense_ok: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    alerta_exif: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    alerta_ela: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    exif_fecha_captura: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    exif_lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    exif_lon: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    exif_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    pii_rostros_difuminados: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    embedding_siglip_768: Mapped[list[float] | None] = mapped_column(Vector(768), nullable=True)

    siniestro: Mapped[Siniestro] = relationship(back_populates="fotos")


class PresupuestoTaller(TenantScopedMixin, TimestampMixin, Base):
    """Cabecera del presupuesto presentado por el taller mecánico para auditoría."""

    __tablename__ = "presupuestos_taller"
    __table_args__ = (
        CheckConstraint(
            "total_presupuestado >= 0",
            name="presupuesto_total_no_negativo",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    siniestro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    taller_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    taller_cuit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    numero_presupuesto: Mapped[str] = mapped_column(String(64), nullable=False)
    moneda: Mapped[str] = mapped_column(
        String(3), nullable=False, default="ARS", server_default=text("'ARS'")
    )
    total_presupuestado: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    observaciones_taller: Mapped[str | None] = mapped_column(Text, nullable=True)

    siniestro: Mapped[Siniestro] = relationship(back_populates="presupuestos")
    items: Mapped[list[ItemPresupuestoTaller]] = relationship(
        back_populates="presupuesto", cascade="all, delete-orphan"
    )


class ItemPresupuestoTaller(TenantScopedMixin, TimestampMixin, Base):
    """Renglón individual del presupuesto del taller cotizado en NUMERIC(14,2)."""

    __tablename__ = "items_presupuesto_taller"
    __table_args__ = (
        CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="item_presupuesto_pieza_valida",
        ),
        CheckConstraint(
            f"accion_cotizada IN {enum_values_sql(TechnicalAction)}",
            name="item_presupuesto_accion_valida",
        ),
        CheckConstraint("horas_chapa_cotizadas >= 0", name="item_horas_no_negativas"),
        CheckConstraint("panos_pintura_cotizados >= 0", name="item_panos_no_negativos"),
        CheckConstraint("costo_repuesto_cotizado >= 0", name="item_repuesto_no_negativo"),
        CheckConstraint("costo_mano_obra_cotizado >= 0", name="item_mano_obra_no_negativa"),
        CheckConstraint("subtotal_item_cotizado >= 0", name="item_subtotal_no_negativo"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    presupuesto_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("presupuestos_taller.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    codigo_pieza: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    descripcion_taller: Mapped[str] = mapped_column(String(240), nullable=False)
    accion_cotizada: Mapped[str] = mapped_column(String(64), nullable=False)
    horas_chapa_cotizadas: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    panos_pintura_cotizados: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    costo_repuesto_cotizado: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    costo_mano_obra_cotizado: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    subtotal_item_cotizado: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    presupuesto: Mapped[PresupuestoTaller] = relationship(back_populates="items")
