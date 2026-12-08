"""Esquemas Pydantic v2 cerrados para percepción VLM, telemetría FinOps y antifraude."""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import (
    PhysicalSeverity,
    PieceCode,
    SiniestroEstado,
    TechnicalAction,
    VlmModelTier,
)

_QUANT_4 = Decimal("0.0001")
_QUANT_6 = Decimal("0.000001")

PIECE_DISPLAY_NAMES: dict[PieceCode, str] = {
    PieceCode.PIEZA_PARAGOLPES_DEL: "Paragolpes Delantero",
    PieceCode.PIEZA_PARAGOLPES_TRAS: "Paragolpes Trasero",
    PieceCode.PIEZA_CAPOT: "Capot Delantero",
    PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: "Guardabarros Delantero Izquierdo",
    PieceCode.PIEZA_GUARDABARROS_DEL_DER: "Guardabarros Delantero Derecho",
    PieceCode.PIEZA_PUERTA_DEL_IZQ: "Puerta Delantera Izquierda",
    PieceCode.PIEZA_PUERTA_DEL_DER: "Puerta Delantera Derecha",
    PieceCode.PIEZA_PUERTA_TRAS_IZQ: "Puerta Trasera Izquierda",
    PieceCode.PIEZA_PUERTA_TRAS_DER: "Puerta Trasera Derecha",
    PieceCode.PIEZA_PANEL_TRAS_IZQ: "Panel Lateral Trasero Izquierdo",
    PieceCode.PIEZA_OPTICA_DEL_IZQ: "Óptica Delantera Izquierda",
    PieceCode.PIEZA_OPTICA_DEL_DER: "Óptica Delantera Derecha",
}


def _quantize_score(value: Decimal) -> Decimal:
    """Cuantiza métricas normalizadas (confianza / similitud) a 4 decimales."""
    return value.quantize(_QUANT_4, rounding=ROUND_HALF_UP)


def _quantize_usd(value: Decimal) -> Decimal:
    """Cuantiza costos FinOps de telemetría en USD a 6 decimales."""
    return value.quantize(_QUANT_6, rounding=ROUND_HALF_UP)


class PreexistenceCheck(BaseModel):
    """Indicador de presencia previa del daño en fotos de alta de póliza."""

    model_config = ConfigDict(extra="forbid")

    present_in_onboarding_photos: bool = False


class DetectedDamageItem(BaseModel):
    """Detección física individual de daño vehicular (cero campos monetarios)."""

    model_config = ConfigDict(extra="forbid")

    piece_id: PieceCode
    display_name: str = Field(min_length=2, max_length=160)
    physical_severity: PhysicalSeverity
    technical_action_prescribed: TechnicalAction
    requires_piece_replacement: bool
    bounding_box_normalized: list[float]
    preexistence_check: PreexistenceCheck = Field(default_factory=PreexistenceCheck)
    confidence: Decimal | None = Field(
        default=None,
        ge=Decimal("0.0000"),
        le=Decimal("1.0000"),
    )
    foto_siniestro_id: UUID | None = None
    physical_notes: str | None = Field(default=None, max_length=500)

    @field_validator("display_name")
    @classmethod
    def _clean_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("display_name debe contener al menos 2 caracteres visibles.")
        return cleaned

    @field_validator("physical_notes")
    @classmethod
    def _clean_physical_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("bounding_box_normalized", mode="before")
    @classmethod
    def _reject_booleans_in_bbox(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)) and any(isinstance(item, bool) for item in value):
            raise ValueError("bounding_box_normalized no acepta valores booleanos.")
        return value

    @field_validator("bounding_box_normalized")
    @classmethod
    def _validate_bounding_box(cls, value: list[float]) -> list[float]:
        if len(value) != 4:
            raise ValueError("bounding_box_normalized debe contener exactamente 4 coordenadas.")
        if not all(math.isfinite(coord) and 0.0 <= coord <= 1.0 for coord in value):
            raise ValueError(
                "Cada coordenada de bounding_box_normalized debe ser finita y estar en [0.0, 1.0]."
            )
        ymin, xmin, ymax, xmax = value
        if ymin >= ymax or xmin >= xmax:
            raise ValueError("bounding_box_normalized debe cumplir ymin < ymax y xmin < xmax.")
        return value

    @field_validator("confidence")
    @classmethod
    def _quantize_confidence(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return _quantize_score(value)

    @model_validator(mode="after")
    def _validate_replacement_consistency(self) -> DetectedDamageItem:
        if (
            self.technical_action_prescribed == TechnicalAction.REEMPLAZAR
            and not self.requires_piece_replacement
        ):
            raise ValueError(
                "requires_piece_replacement debe ser True cuando la acción prescrita es REEMPLAZAR."
            )
        if (
            self.technical_action_prescribed == TechnicalAction.SIN_DANO_NO_INTERVENIR
            and self.requires_piece_replacement
        ):
            raise ValueError(
                "requires_piece_replacement debe ser False cuando la acción es "
                "SIN_DANO_NO_INTERVENIR."
            )
        return self


class VlmPerceptionOutput(BaseModel):
    """Contrato estricto de salida VLM (prohibido incluir montos o telemetría)."""

    model_config = ConfigDict(extra="forbid")

    detected_damages: list[DetectedDamageItem] = Field(default_factory=list, max_length=30)
    requires_mechanical_pit_inspection: bool = False
    perception_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("perception_notes")
    @classmethod
    def _clean_perception_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class TokensUsage(BaseModel):
    """Conteo de tokens consumidos por la invocación al proveedor VLM."""

    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_total_tokens(self) -> TokensUsage:
        if self.total_tokens < self.prompt_tokens + self.completion_tokens:
            raise ValueError(
                "total_tokens debe ser mayor o igual a prompt_tokens + completion_tokens."
            )
        return self


class AiExecutionTelemetry(BaseModel):
    """Telemetría operativa FinOps y de resiliencia de ejecución VLM."""

    model_config = ConfigDict(extra="forbid")

    vlm_backend: str = Field(min_length=2, max_length=32)
    vlm_model_tier: VlmModelTier
    vlm_model_name: str = Field(min_length=1, max_length=128)
    latency_ms: int = Field(ge=0)
    tokens_usage: TokensUsage
    estimated_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0.000000"))
    fallback_triggered: bool = False
    circuit_breaker_state: Literal["CLOSED", "OPEN", "HALF_OPEN"] = "CLOSED"
    degraded_reason: str | None = Field(default=None, max_length=64)

    @field_validator("vlm_backend", "vlm_model_name")
    @classmethod
    def _strip_required_str(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El campo de telemetría no puede estar vacío.")
        return cleaned

    @field_validator("estimated_cost_usd")
    @classmethod
    def _quantize_estimated_cost(cls, value: Decimal) -> Decimal:
        return _quantize_usd(value)


class FraudAndDuplicateScreening(BaseModel):
    """Resultado de búsqueda vectorial pgvector para detección de duplicados/fraude."""

    model_config = ConfigDict(extra="forbid")

    max_cosine_similarity: Decimal = Field(
        default=Decimal("0.0000"),
        ge=Decimal("0.0000"),
        le=Decimal("1.0000"),
    )
    duplicate_detected: bool = False
    twin_claim_id: UUID | None = None
    matched_photo_id: UUID | None = None

    @field_validator("max_cosine_similarity")
    @classmethod
    def _quantize_similarity(cls, value: Decimal) -> Decimal:
        return _quantize_score(value)


class VisionDamageAssessmentResponse(BaseModel):
    """Respuesta canónica del endpoint analyze-damage (cero campos monetarios de siniestro)."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    dictamen_id: UUID | None = None
    claim_status: SiniestroEstado | None = None
    ai_execution_telemetry: AiExecutionTelemetry
    fraud_and_duplicate_screening: FraudAndDuplicateScreening
    detected_damages: list[DetectedDamageItem] = Field(default_factory=list)
    requires_mechanical_pit_inspection: bool = False


class AnalyzeDamageRequest(BaseModel):
    """Parámetros de control para disparar el análisis perceptual del siniestro."""

    model_config = ConfigDict(extra="forbid")

    force_tier: Literal["TIER_1", "TIER_2"] | None = None
    include_budget_context: bool = True
    prefer_failover: bool = True
