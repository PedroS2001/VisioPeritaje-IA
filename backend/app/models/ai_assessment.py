"""Modelos ORM del plano de percepción IA (sin importes financieros de siniestro)."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TenantScopedMixin, TimestampMixin
from app.models.enums import (
    PhysicalSeverity,
    PieceCode,
    TechnicalAction,
    VlmModelTier,
    enum_values_sql,
)

if TYPE_CHECKING:
    from app.models.claim import Siniestro


class DictamenPericialIA(TenantScopedMixin, TimestampMixin, Base):
    """Resultado perceptual del VLM y telemetría operativa FinOps/antifraude."""

    __tablename__ = "dictamenes_periciales_ia"
    __table_args__ = (
        CheckConstraint(
            f"vlm_model_tier IN {enum_values_sql(VlmModelTier)}",
            name="dictamen_vlm_tier_valido",
        ),
        CheckConstraint("latency_ms >= 0", name="dictamen_latency_no_negativa"),
        CheckConstraint("prompt_tokens >= 0", name="dictamen_prompt_tokens_no_negativos"),
        CheckConstraint("completion_tokens >= 0", name="dictamen_completion_tokens_no_negativos"),
        CheckConstraint("total_tokens >= 0", name="dictamen_total_tokens_no_negativos"),
        CheckConstraint("telemetry_estimated_cost_usd >= 0", name="dictamen_cost_usd_no_negativo"),
        CheckConstraint(
            "max_cosine_similarity >= 0 AND max_cosine_similarity <= 1",
            name="dictamen_cosine_en_rango",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    siniestro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vlm_backend: Mapped[str] = mapped_column(String(32), nullable=False)
    vlm_model_tier: Mapped[str] = mapped_column(String(64), nullable=False)
    vlm_model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    telemetry_estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0.000000")
    )
    max_cosine_similarity: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), nullable=False, default=Decimal("0.0000")
    )
    duplicate_detected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    twin_claim_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("siniestros.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    raw_structured_response_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    siniestro: Mapped[Siniestro] = relationship(
        back_populates="dictamenes_ia",
        foreign_keys=[siniestro_id],
    )
    detecciones: Mapped[list[DeteccionPiezaIA]] = relationship(
        back_populates="dictamen", cascade="all, delete-orphan"
    )


class DeteccionPiezaIA(TenantScopedMixin, TimestampMixin, Base):
    """Detección física individual de pieza dañada (prohibido incluir montos u horas)."""

    __tablename__ = "detecciones_pieza_ia"
    __table_args__ = (
        CheckConstraint(
            f"codigo_pieza IN {enum_values_sql(PieceCode)}",
            name="deteccion_codigo_pieza_valido",
        ),
        CheckConstraint(
            f"severidad_fisica IN {enum_values_sql(PhysicalSeverity)}",
            name="deteccion_severidad_valida",
        ),
        CheckConstraint(
            f"accion_tecnica_prescrita IN {enum_values_sql(TechnicalAction)}",
            name="deteccion_accion_valida",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    dictamen_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dictamenes_periciales_ia.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    foto_siniestro_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("fotos_siniestro.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    codigo_pieza: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    severidad_fisica: Mapped[str] = mapped_column(String(64), nullable=False)
    accion_tecnica_prescrita: Mapped[str] = mapped_column(String(64), nullable=False)
    requiere_reemplazo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    bounding_box_normalized: Mapped[list[float]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    presente_en_inspeccion_previa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    confianza_perceptual: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    notas_fisicas: Mapped[str | None] = mapped_column(Text, nullable=True)

    dictamen: Mapped[DictamenPericialIA] = relationship(back_populates="detecciones")
