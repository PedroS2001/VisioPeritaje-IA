"""Endpoint de analítica FinOps, ahorro CESVI, alertas antifraude y SLA Art. 56."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import get_tenant_db_session, require_roles
from app.models.ai_assessment import DictamenPericialIA
from app.models.claim import Siniestro
from app.models.enums import LiquidacionEstado, SiniestroEstado, UserRole, VlmModelTier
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

_CLOSED_CLAIM_STATES = (
    SiniestroEstado.LIQUIDADO_OFICIAL.value,
    SiniestroEstado.RECHAZADO.value,
)
_FINAL_LIQ_STATES = (
    LiquidacionEstado.APROBADA_OFICIAL.value,
    LiquidacionEstado.RECHAZADA.value,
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


def _count_tenant_dlq_entries(entries: list[Any], tenant_id_str: str) -> int:
    """Cuenta entradas DLQ pertenecientes estrictamente al tenant autenticado."""
    count = 0
    for item in entries:
        if isinstance(item, dict):
            if str(item.get("tenant_id", "")) == tenant_id_str:
                count += 1
            continue
        if isinstance(item, (bytes, bytearray)):
            item = item.decode("utf-8", errors="ignore")
        if isinstance(item, str):
            try:
                parsed = json.loads(item)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict) and str(parsed.get("tenant_id", "")) == tenant_id_str:
                count += 1
    return count


async def _read_resilience_telemetry(
    request: Request,
    settings: Settings,
    tenant_id: UUID,
) -> tuple[Literal["CLOSED", "OPEN"], int]:
    """Consulta Circuit Breaker y DLQ filtrada por tenant con fallback seguro ante caída Redis."""
    orchestrator = getattr(request.app.state, "vlm_orchestrator", None)
    redis_client = getattr(request.app.state, "redis_client", None)
    tenant_id_str = str(tenant_id)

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
            raw_entries = await redis_client.lrange(DLQ_VLM_FAILED_KEY, 0, -1)
            dlq_count = _count_tenant_dlq_entries(list(raw_entries or ()), tenant_id_str)
        except Exception:
            logger.warning(
                "Redis no disponible al consultar DLQ en analytics; usando fallback en memoria",
                extra={"event": "analytics_dlq_fallback"},
            )
            if orchestrator is not None and hasattr(orchestrator, "in_memory_dlq"):
                dlq_count = _count_tenant_dlq_entries(
                    list(orchestrator.in_memory_dlq), tenant_id_str
                )
    elif orchestrator is not None and hasattr(orchestrator, "in_memory_dlq"):
        dlq_count = _count_tenant_dlq_entries(list(orchestrator.in_memory_dlq), tenant_id_str)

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

    status_rows = (
        await db.execute(
            select(Siniestro.estado, func.count(Siniestro.id))
            .where(Siniestro.tenant_id == tenant_id)
            .group_by(Siniestro.estado)
        )
    ).all()
    claims_by_status = {str(row[0]): int(row[1]) for row in status_rows}
    total_claims = sum(claims_by_status.values())

    flags_agg = (
        await db.execute(
            select(
                func.coalesce(
                    func.sum(case((Siniestro.flag_sospecha_fraude.is_(True), 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((Siniestro.flag_alerta_exif.is_(True), 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((Siniestro.flag_destruccion_total.is_(True), 1), else_=0)), 0
                ),
            ).where(Siniestro.tenant_id == tenant_id)
        )
    ).one()
    fraud_alerts_count = int(flags_agg[0] or 0)
    exif_alerts_count = int(flags_agg[1] or 0)
    total_loss_claims_count = int(flags_agg[2] or 0)

    open_claim_filter = (
        Siniestro.tenant_id == tenant_id,
        ~Siniestro.estado.in_(_CLOSED_CLAIM_STATES),
        or_(
            LiquidacionOficial.id.is_(None),
            ~LiquidacionOficial.estado.in_(_FINAL_LIQ_STATES),
        ),
    )

    # Misma semántica de (sla_vencimiento_art56 - now_utc).days en PostgreSQL
    cutoff_expired = now_utc
    cutoff_rojo = now_utc + timedelta(days=4)
    cutoff_amarillo = now_utc + timedelta(days=11)

    sla_agg = (
        await db.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (Siniestro.sla_vencimiento_art56 < cutoff_expired, 1),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Siniestro.sla_vencimiento_art56 >= cutoff_expired)
                                & (Siniestro.sla_vencimiento_art56 < cutoff_rojo),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Siniestro.sla_vencimiento_art56 >= cutoff_rojo)
                                & (Siniestro.sla_vencimiento_art56 < cutoff_amarillo),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (Siniestro.sla_vencimiento_art56 >= cutoff_amarillo, 1),
                            else_=0,
                        )
                    ),
                    0,
                ),
            )
            .select_from(Siniestro)
            .outerjoin(LiquidacionOficial, LiquidacionOficial.siniestro_id == Siniestro.id)
            .where(*open_claim_filter)
        )
    ).one()

    sla_summary: dict[SlaSemaphoreStatus, int] = {
        SlaSemaphoreStatus.VERDE: int(sla_agg[3] or 0),
        SlaSemaphoreStatus.AMARILLO: int(sla_agg[2] or 0),
        SlaSemaphoreStatus.ROJO: int(sla_agg[1] or 0),
        SlaSemaphoreStatus.VENCIDO: int(sla_agg[0] or 0),
    }

    urgent_rows = (
        await db.execute(
            select(
                Siniestro.id,
                Siniestro.numero_siniestro,
                Siniestro.estado,
                Siniestro.fecha_denuncia,
                Siniestro.sla_vencimiento_art56,
            )
            .select_from(Siniestro)
            .outerjoin(LiquidacionOficial, LiquidacionOficial.siniestro_id == Siniestro.id)
            .where(*open_claim_filter)
            .order_by(Siniestro.sla_vencimiento_art56.asc(), Siniestro.numero_siniestro.asc())
            .limit(10)
        )
    ).all()

    sla_urgent_claims: list[SlaUrgentClaimItem] = []
    for row in urgent_rows:
        sla = evaluate_sla_art56(row.fecha_denuncia, row.sla_vencimiento_art56, now=now_utc)
        sla_urgent_claims.append(
            SlaUrgentClaimItem(
                claim_id=row.id,
                numero_siniestro=row.numero_siniestro,
                estado=SiniestroEstado(row.estado),
                sla_vencimiento_art56=sla.sla_vencimiento_art56,
                dias_restantes=sla.dias_restantes,
                semaforo=sla.semaforo,
            )
        )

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

    cb_state, dlq_count = await _read_resilience_telemetry(request, settings, tenant_id)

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
