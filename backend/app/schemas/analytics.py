"""Esquemas Pydantic v2 para analítica FinOps, tokenomics, antifraude y SLA Art. 56."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import SiniestroEstado, VlmModelTier
from app.schemas.settlement import SlaSemaphoreStatus

_QUANT_2 = Decimal("0.01")
_QUANT_4 = Decimal("0.0001")
_QUANT_6 = Decimal("0.000001")


def _q2(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("El valor numérico debe ser finito.")
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _q4(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("El valor numérico debe ser finito.")
    return value.quantize(_QUANT_4, rounding=ROUND_HALF_UP)


def _q6(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("El valor numérico debe ser finito.")
    return value.quantize(_QUANT_6, rounding=ROUND_HALF_UP)


class TierUsageBreakdown(BaseModel):
    """Desglose operativo FinOps por tier o proveedor VLM ejecutado."""

    model_config = ConfigDict(extra="forbid")

    vlm_model_tier: VlmModelTier
    analyses_count: int
    total_tokens: int
    estimated_cost_usd: Decimal
    avg_latency_ms: Decimal

    @field_validator("estimated_cost_usd")
    @classmethod
    def _quantize_usd(cls, value: Decimal) -> Decimal:
        return _q6(value)

    @field_validator("avg_latency_ms")
    @classmethod
    def _quantize_latency(cls, value: Decimal) -> Decimal:
        return _q2(value)


class SlaUrgentClaimItem(BaseModel):
    """Siniestro priorizado por vencimiento del plazo legal Art. 56 Ley 17.418."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    numero_siniestro: str
    estado: SiniestroEstado
    sla_vencimiento_art56: datetime
    dias_restantes: int
    semaforo: SlaSemaphoreStatus


class FinOpsAnalyticsResponse(BaseModel):
    """Tablero consolidado FinOps, ahorros CESVI, alertas antifraude y SLA."""

    model_config = ConfigDict(extra="forbid")

    generated_at_utc: datetime
    active_llm_backend: str
    total_claims: int
    claims_by_status: dict[str, int]
    ai_analyses_count: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_tokens: int
    total_ai_cost_usd: Decimal
    avg_ai_cost_per_analysis_usd: Decimal
    daily_ai_cost_usd: Decimal
    daily_budget_usd: Decimal
    max_cost_per_claim_usd: Decimal
    avg_latency_ms: Decimal
    tier_breakdown: list[TierUsageBreakdown]
    circuit_breaker_state: Literal["CLOSED", "OPEN"]
    dlq_vlm_failed_count: int
    total_presupuesto_taller_ars: Decimal
    total_baremo_cesvi_ars: Decimal
    total_ahorro_sobreprecio_ars: Decimal
    total_indemnizacion_neta_ars: Decimal
    porcentaje_ahorro_promedio: Decimal
    fraud_alerts_count: int
    exif_alerts_count: int
    total_loss_claims_count: int
    max_cosine_similarity_observed: Decimal
    sla_art56_summary: dict[SlaSemaphoreStatus, int]
    sla_urgent_claims: list[SlaUrgentClaimItem]

    @field_validator(
        "total_ai_cost_usd",
        "avg_ai_cost_per_analysis_usd",
        "daily_ai_cost_usd",
        "daily_budget_usd",
        "max_cost_per_claim_usd",
    )
    @classmethod
    def _quantize_usd_fields(cls, value: Decimal) -> Decimal:
        return _q6(value)

    @field_validator(
        "avg_latency_ms",
        "total_presupuesto_taller_ars",
        "total_baremo_cesvi_ars",
        "total_ahorro_sobreprecio_ars",
        "total_indemnizacion_neta_ars",
        "porcentaje_ahorro_promedio",
    )
    @classmethod
    def _quantize_money_fields(cls, value: Decimal) -> Decimal:
        return _q2(value)

    @field_validator("max_cosine_similarity_observed")
    @classmethod
    def _quantize_similarity(cls, value: Decimal) -> Decimal:
        return _q4(value)


class DlqIncidentItemResponse(BaseModel):
    """Incidente en cola DLQ (`dlq:vlm_failed`) perteneciente al tenant autenticado."""

    model_config = ConfigDict(extra="forbid")

    dlq_id: str
    claim_id: UUID
    numero_siniestro: str
    claim_estado: SiniestroEstado | None = None
    backend: str
    tier: str
    reason: str
    error_code: str
    circuit_breaker_state: Literal["CLOSED", "OPEN", "HALF_OPEN"]
    request_id: str | None = None
    sla_vencimiento_art56: str | None = None
    failed_at_utc: str


class DlqListResponse(BaseModel):
    """Listado multi-tenant de incidentes VLM pendientes en DLQ y estado del Circuit Breaker."""

    model_config = ConfigDict(extra="forbid")

    generated_at_utc: datetime
    active_llm_backend: str
    circuit_breaker_state: Literal["CLOSED", "OPEN"]
    total: int
    items: list[DlqIncidentItemResponse]


class DlqRetryResponse(BaseModel):
    """Resultado de reprocesamiento manual desde FinOps de un expediente en DLQ."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    numero_siniestro: str
    retried_at_utc: datetime
    removed_dlq_entries: int
    fallback_triggered: bool
    degraded_reason: str | None = None
    claim_status: SiniestroEstado
    vlm_backend: str
    vlm_model_tier: str
    audit_log_id: UUID
