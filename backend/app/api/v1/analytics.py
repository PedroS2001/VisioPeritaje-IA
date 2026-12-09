"""Endpoint de analítica FinOps, ahorro CESVI, alertas antifraude y SLA Art. 56."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import get_tenant_db_session, require_roles
from app.models.ai_assessment import DictamenPericialIA
from app.models.claim import Siniestro
from app.models.enums import SiniestroEstado, UserRole, VlmModelTier
from app.models.identity import User
from app.models.settlement import LiquidacionOficial
from app.schemas.analytics import (
    FinOpsAnalyticsResponse,
    SlaUrgentClaimItem,
    TierUsageBreakdown,
)
from app.schemas.settlement import SlaSemaphoreStatus
from app.services.settlement_engine import evaluate_sla_art56
from app.services.vlm.orchestrator import DLQ_VLM_FAILED_KEY

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analytics", tags=["analytics"])

_ZERO_ARS = Decimal("0.00")
_ZERO_USD = Decimal("0.000000")
_ZERO_COSINE = Decimal("0.0000")
_HUNDRED = Decimal("100.00")
_QUANT_2 = Decimal("0.01")
_QUANT_4 = Decimal("0.0001")
_QUANT_6 = Decimal("0.000001")

_CLOSED_CLAIM_STATES = frozenset(
    {
        SiniestroEstado.LIQUIDADO_OFICIAL.value,
        SiniestroEstado.RECHAZADO.value,
    }
)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _q4(value: Decimal) -> Decimal:
    return value.quantize(_QUANT_4, rounding=ROUND_HALF_UP)


def _q6(value: Decimal) -> Decimal:
    return value.quantize(_QUANT_6, rounding=ROUND_HALF_UP)


def _to_dec(raw: object, *, default: Decimal) -> Decimal:
    if raw is None:
        return default
    return Decimal(str(raw))


async def _read_resilience_telemetry(
    request: Request,
    settings: Settings,
) -> tuple[Literal["CLOSED", "OPEN"], int]:
    """Consulta estado del Circuit Breaker y largo de DLQ con fallback seguro ante caída Redis."""
    orchestrator = getattr(request.app.state, "vlm_orchestrator", None)
    redis_client = getattr(request.app.state, "redis_client", None)

    cb_state: Literal["CLOSED", "OPEN"] = "CLOSED"
    if orchestrator is not None and hasattr(orchestrator, "circuit_breaker"):
        try:
            cb_state = await orchestrator.circuit_breaker.get_state(settings.llm_backend)
        except Exception:
            logger.warning(
                "No se pudo leer el estado del Circuit Breaker en analytics; fallback CLOSED",
                extra={"event": "analytics_cb_fallback"},
            )
            cb_state = "CLOSED"

    dlq_count = 0
    if redis_client is not None:
        try:
            dlq_count = int(await redis_client.llen(DLQ_VLM_FAILED_KEY))
        except Exception:
            logger.warning(
                "Redis no disponible al consultar DLQ en analytics; usando fallback en memoria",
                extra={"event": "analytics_dlq_fallback"},
            )
            if orchestrator is not None and hasattr(orchestrator, "in_memory_dlq"):
                dlq_count = len(orchestrator.in_memory_dlq)
    elif orchestrator is not None and hasattr(orchestrator, "in_memory_dlq"):
        dlq_count = len(orchestrator.in_memory_dlq)

    return cb_state, dlq_count


@router.get(
    "/finops",
    response_model=FinOpsAnalyticsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_finops_analytics(
    request: Request,
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> FinOpsAnalyticsResponse:
    """Devuelve métricas FinOps, ahorros CESVI, alertas antifraude y semáforo SLA Art. 56."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    tenant_id = current_user.tenant_id
    now_utc = datetime.now(UTC)
    day_start_utc = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)

    claims_rows = (
        await db.execute(
            select(
                Siniestro.id,
                Siniestro.numero_siniestro,
                Siniestro.estado,
                Siniestro.fecha_denuncia,
                Siniestro.sla_vencimiento_art56,
                Siniestro.flag_sospecha_fraude,
                Siniestro.flag_alerta_exif,
                Siniestro.flag_destruccion_total,
            ).where(Siniestro.tenant_id == tenant_id)
        )
    ).all()

    total_claims = len(claims_rows)
    claims_by_status: dict[str, int] = {}
    fraud_alerts_count = 0
    exif_alerts_count = 0
    total_loss_claims_count = 0
    sla_summary: dict[SlaSemaphoreStatus, int] = {
        SlaSemaphoreStatus.VERDE: 0,
        SlaSemaphoreStatus.AMARILLO: 0,
        SlaSemaphoreStatus.ROJO: 0,
        SlaSemaphoreStatus.VENCIDO: 0,
    }
    urgent_candidates: list[SlaUrgentClaimItem] = []

    for row in claims_rows:
        claims_by_status[row.estado] = claims_by_status.get(row.estado, 0) + 1
        if row.flag_sospecha_fraude:
            fraud_alerts_count += 1
        if row.flag_alerta_exif:
            exif_alerts_count += 1
        if row.flag_destruccion_total:
            total_loss_claims_count += 1

        if row.estado not in _CLOSED_CLAIM_STATES:
            sla = evaluate_sla_art56(
                row.fecha_denuncia,
                row.sla_vencimiento_art56,
                now=now_utc,
            )
            sla_summary[sla.semaforo] += 1
            urgent_candidates.append(
                SlaUrgentClaimItem(
                    claim_id=row.id,
                    numero_siniestro=row.numero_siniestro,
                    estado=SiniestroEstado(row.estado),
                    sla_vencimiento_art56=sla.sla_vencimiento_art56,
                    dias_restantes=sla.dias_restantes,
                    semaforo=sla.semaforo,
                )
            )

    urgent_candidates.sort(key=lambda item: (item.dias_restantes, item.numero_siniestro))
    sla_urgent_claims = urgent_candidates[:10]

    ai_agg = (
        await db.execute(
            select(
                func.count(DictamenPericialIA.id),
                func.coalesce(func.sum(DictamenPericialIA.prompt_tokens), 0),
                func.coalesce(func.sum(DictamenPericialIA.completion_tokens), 0),
                func.coalesce(func.sum(DictamenPericialIA.total_tokens), 0),
                func.coalesce(func.sum(DictamenPericialIA.telemetry_estimated_cost_usd), _ZERO_USD),
                func.coalesce(func.sum(DictamenPericialIA.latency_ms), 0),
                func.coalesce(func.max(DictamenPericialIA.max_cosine_similarity), _ZERO_COSINE),
            ).where(DictamenPericialIA.tenant_id == tenant_id)
        )
    ).one()

    ai_analyses_count = int(ai_agg[0] or 0)
    total_prompt_tokens = int(ai_agg[1] or 0)
    total_completion_tokens = int(ai_agg[2] or 0)
    total_tokens = int(ai_agg[3] or 0)
    total_ai_cost_usd = _q6(_to_dec(ai_agg[4], default=_ZERO_USD))
    total_latency_ms = Decimal(int(ai_agg[5] or 0))
    max_cosine_observed = _q4(_to_dec(ai_agg[6], default=_ZERO_COSINE))

    if ai_analyses_count > 0:
        count_dec = Decimal(ai_analyses_count)
        avg_ai_cost_usd = _q6(total_ai_cost_usd / count_dec)
        avg_latency_ms = _q2(total_latency_ms / count_dec)
    else:
        avg_ai_cost_usd = _ZERO_USD
        avg_latency_ms = _ZERO_ARS

    daily_cost_raw = (
        await db.execute(
            select(
                func.coalesce(func.sum(DictamenPericialIA.telemetry_estimated_cost_usd), _ZERO_USD)
            ).where(
                DictamenPericialIA.tenant_id == tenant_id,
                DictamenPericialIA.created_at >= day_start_utc,
            )
        )
    ).scalar_one()
    daily_ai_cost_usd = _q6(_to_dec(daily_cost_raw, default=_ZERO_USD))

    tier_rows = (
        await db.execute(
            select(
                DictamenPericialIA.vlm_model_tier,
                func.count(DictamenPericialIA.id),
                func.coalesce(func.sum(DictamenPericialIA.total_tokens), 0),
                func.coalesce(func.sum(DictamenPericialIA.telemetry_estimated_cost_usd), _ZERO_USD),
                func.coalesce(func.sum(DictamenPericialIA.latency_ms), 0),
            )
            .where(DictamenPericialIA.tenant_id == tenant_id)
            .group_by(DictamenPericialIA.vlm_model_tier)
            .order_by(DictamenPericialIA.vlm_model_tier.asc())
        )
    ).all()

    tier_breakdown: list[TierUsageBreakdown] = []
    for t_row in tier_rows:
        t_count = int(t_row[1] or 0)
        t_tokens = int(t_row[2] or 0)
        t_cost = _q6(_to_dec(t_row[3], default=_ZERO_USD))
        t_lat_sum = Decimal(int(t_row[4] or 0))
        t_avg_lat = _q2(t_lat_sum / Decimal(t_count)) if t_count > 0 else _ZERO_ARS
        tier_breakdown.append(
            TierUsageBreakdown(
                vlm_model_tier=VlmModelTier(t_row[0]),
                analyses_count=t_count,
                total_tokens=t_tokens,
                estimated_cost_usd=t_cost,
                avg_latency_ms=t_avg_lat,
            )
        )

    liq_agg = (
        await db.execute(
            select(
                func.coalesce(func.sum(LiquidacionOficial.total_presupuesto_taller), _ZERO_ARS),
                func.coalesce(func.sum(LiquidacionOficial.total_baremo_cesvi), _ZERO_ARS),
                func.coalesce(
                    func.sum(LiquidacionOficial.ahorro_sobreprecio_detectado), _ZERO_ARS
                ),
                func.coalesce(func.sum(LiquidacionOficial.monto_a_indemnizar_neto), _ZERO_ARS),
            ).where(LiquidacionOficial.tenant_id == tenant_id)
        )
    ).one()

    total_presupuesto_taller_ars = _q2(_to_dec(liq_agg[0], default=_ZERO_ARS))
    total_baremo_cesvi_ars = _q2(_to_dec(liq_agg[1], default=_ZERO_ARS))
    total_ahorro_sobreprecio_ars = _q2(_to_dec(liq_agg[2], default=_ZERO_ARS))
    total_indemnizacion_neta_ars = _q2(_to_dec(liq_agg[3], default=_ZERO_ARS))

    if total_presupuesto_taller_ars > _ZERO_ARS:
        porcentaje_ahorro_promedio = _q2(
            (total_ahorro_sobreprecio_ars * _HUNDRED) / total_presupuesto_taller_ars
        )
    else:
        porcentaje_ahorro_promedio = _ZERO_ARS

    cb_state, dlq_count = await _read_resilience_telemetry(request, settings)

    return FinOpsAnalyticsResponse(
        generated_at_utc=now_utc,
        active_llm_backend=settings.llm_backend,
        total_claims=total_claims,
        claims_by_status=claims_by_status,
        ai_analyses_count=ai_analyses_count,
        total_prompt_tokens=total_prompt_tokens,
        total_completion_tokens=total_completion_tokens,
        total_tokens=total_tokens,
        total_ai_cost_usd=total_ai_cost_usd,
        avg_ai_cost_per_analysis_usd=avg_ai_cost_usd,
        daily_ai_cost_usd=daily_ai_cost_usd,
        daily_budget_usd=_q6(settings.vlm_daily_budget_usd),
        max_cost_per_claim_usd=_q6(settings.vlm_max_cost_per_claim_usd),
        avg_latency_ms=avg_latency_ms,
        tier_breakdown=tier_breakdown,
        circuit_breaker_state=cb_state,
        dlq_vlm_failed_count=dlq_count,
        total_presupuesto_taller_ars=total_presupuesto_taller_ars,
        total_baremo_cesvi_ars=total_baremo_cesvi_ars,
        total_ahorro_sobreprecio_ars=total_ahorro_sobreprecio_ars,
        total_indemnizacion_neta_ars=total_indemnizacion_neta_ars,
        porcentaje_ahorro_promedio=porcentaje_ahorro_promedio,
        fraud_alerts_count=fraud_alerts_count,
        exif_alerts_count=exif_alerts_count,
        total_loss_claims_count=total_loss_claims_count,
        max_cosine_similarity_observed=max_cosine_observed,
        sla_art56_summary=sla_summary,
        sla_urgent_claims=sla_urgent_claims,
    )
