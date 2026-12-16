"""Orquestador resiliente del plano VLM, Circuit Breaker, FinOps y DLQ."""

from __future__ import annotations

import json
import logging
import random
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception_type, stop_after_attempt
from tenacity.wait import wait_base

from app.core.config import Settings, get_settings
from app.core.database import set_tenant_context
from app.models.ai_assessment import DeteccionPiezaIA, DictamenPericialIA
from app.models.claim import FotoSiniestro, Siniestro
from app.models.enums import PieceCode, SiniestroEstado, VlmModelTier
from app.models.identity import User
from app.schemas.vision import (
    AiExecutionTelemetry,
    AnalyzeDamageRequest,
    DetectedDamageItem,
    FraudAndDuplicateScreening,
    PreexistenceCheck,
    TokensUsage,
    VisionDamageAssessmentResponse,
)
from app.services.embeddings import (
    EmbeddingProviderInterface,
    ScreeningTimeoutError,
    compute_and_screen_claim_photos,
    create_embedding_provider,
)
from app.services.storage import (
    StorageAdapter,
    StorageError,
    StorageObjectNotFoundError,
)
from app.services.vlm.base import (
    VLMAnalysisRequest,
    VLMImageInput,
    VLMProviderError,
    VLMProviderInterface,
    VLMProviderResult,
    VLMTransientError,
    quantize_usd,
    resolve_foto_id_for_piece,
)
from app.services.vlm.sanitizer import build_sanitized_vlm_prompt

logger = logging.getLogger(__name__)

DLQ_VLM_FAILED_KEY = "dlq:vlm_failed"

_ZERO_USD = Decimal("0.000000")
_ONE_MILLION_DEC = Decimal("1000000")
_TIER2_DOWNGRADE_THRESHOLD_USD = Decimal("0.015000")
_DAILY_BUDGET_TTL_SECONDS = 86_400  # 24 horas
_CLAIM_BUDGET_TTL_SECONDS = 604_800  # 7 días
_MAX_IMAGES_PER_REQUEST = 6
_IN_MEMORY_DLQ_MAXLEN = 500
_ANALYZABLE_CLAIM_STATES = frozenset(
    {
        SiniestroEstado.EVIDENCIA_CARGADA,
        SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA,
        SiniestroEstado.DERIVADO_PERITAJE_MANUAL,
        SiniestroEstado.EN_ANALISIS_IA,
    }
)
_NON_REANALYZABLE_CLAIM_STATES = frozenset(
    {
        SiniestroEstado.LIQUIDADO_OFICIAL,
        SiniestroEstado.DESTRUCCION_TOTAL,
        SiniestroEstado.RECHAZADO,
        SiniestroEstado.BLOQUEADO_ANTIFRAUDE,
    }
)


def wait_exponential_full_jitter(
    attempt_number: int,
    *,
    multiplier: float = 1.0,
    rng: Callable[[float, float], float] = random.uniform,
) -> float:
    """Calcula espera Exponential Backoff + Full Jitter con tope base de 8 segundos."""
    exponent = max(0, int(attempt_number))
    base_wait = min(8.0, (2**exponent) * 0.5 + rng(0.0, 1.0))
    return max(0.0, base_wait * multiplier)


class WaitExponentialFullJitter(wait_base):
    """Estrategia Tenacity basada en Exponential Backoff + Full Jitter."""

    def __init__(
        self,
        *,
        multiplier: float = 1.0,
        rng: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self._multiplier = multiplier
        self._rng = rng

    def __call__(self, retry_state: RetryCallState) -> float:
        attempt_number = max(0, int(getattr(retry_state, "attempt_number", 0)))
        return wait_exponential_full_jitter(
            attempt_number,
            multiplier=self._multiplier,
            rng=self._rng,
        )


class RedisCircuitBreaker:
    """Circuit Breaker distribuido en Redis con fallback seguro en memoria local."""

    def __init__(
        self,
        *,
        redis_client: Redis | None = None,
        settings: Settings | None = None,
        failure_threshold: int | None = None,
        window_seconds: int | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self._redis = redis_client
        self.failure_threshold = (
            failure_threshold
            if failure_threshold is not None
            else cfg.vlm_circuit_breaker_failures
        )
        self.window_seconds = (
            window_seconds
            if window_seconds is not None
            else cfg.vlm_circuit_breaker_window_seconds
        )
        self._memory_failures: dict[str, int] = {}
        self._memory_failure_expires: dict[str, float] = {}
        self._memory_open_until: dict[str, float] = {}

    @staticmethod
    def _failures_key(backend: str) -> str:
        return f"cb:vlm:{backend}:failures"

    @staticmethod
    def _open_until_key(backend: str) -> str:
        return f"cb:vlm:{backend}:open_until"

    def _memory_get_state(self, backend: str) -> Literal["CLOSED", "OPEN"]:
        now = time.time()
        open_until = self._memory_open_until.get(backend)
        if open_until is not None:
            if now < open_until:
                return "OPEN"
            self._memory_open_until.pop(backend, None)
            self._memory_failures.pop(backend, None)
            self._memory_failure_expires.pop(backend, None)
        return "CLOSED"

    def _memory_record_success(self, backend: str) -> None:
        self._memory_failures.pop(backend, None)
        self._memory_failure_expires.pop(backend, None)
        self._memory_open_until.pop(backend, None)

    def _memory_record_failure(self, backend: str) -> Literal["CLOSED", "OPEN"]:
        now = time.time()
        expires_at = self._memory_failure_expires.get(backend)
        if expires_at is None or now >= expires_at:
            count = 1
            self._memory_failure_expires[backend] = now + self.window_seconds
        else:
            count = self._memory_failures.get(backend, 0) + 1
        self._memory_failures[backend] = count

        if count >= self.failure_threshold:
            self._memory_open_until[backend] = now + self.window_seconds
            return "OPEN"
        return "CLOSED"

    async def get_state(self, backend: str) -> Literal["CLOSED", "OPEN"]:
        """Obtiene el estado actual ('CLOSED' o 'OPEN') del Circuit Breaker para el backend."""
        if self._redis is None:
            return self._memory_get_state(backend)

        try:
            open_raw = await self._redis.get(self._open_until_key(backend))
            if open_raw is None:
                return "CLOSED"
            try:
                open_until = float(open_raw)
            except (TypeError, ValueError):
                return "OPEN"
            if time.time() < open_until:
                return "OPEN"
            await self._redis.delete(self._open_until_key(backend))
            return "CLOSED"
        except Exception:
            logger.warning(
                "Redis no disponible en Circuit Breaker get_state; usando memoria local",
                extra={"event": "cb_redis_fallback", "vlm_backend": backend},
            )
            return self._memory_get_state(backend)

    async def record_success(self, backend: str) -> None:
        """Reinicia contadores de fallo y cierra el Circuit Breaker tras invocación exitosa."""
        if self._redis is None:
            self._memory_record_success(backend)
            return

        try:
            await self._redis.delete(
                self._failures_key(backend),
                self._open_until_key(backend),
            )
        except Exception:
            logger.warning(
                "Redis no disponible en Circuit Breaker record_success; usando memoria local",
                extra={"event": "cb_redis_fallback", "vlm_backend": backend},
            )
            self._memory_record_success(backend)

    async def record_failure(self, backend: str) -> Literal["CLOSED", "OPEN"]:
        """Registra un fallo dentro de la ventana temporal y abre el circuito al alcanzar umbral."""
        if self._redis is None:
            return self._memory_record_failure(backend)

        failures_key = self._failures_key(backend)
        open_until_key = self._open_until_key(backend)
        try:
            if hasattr(self._redis, "pipeline"):
                async with self._redis.pipeline(transaction=True) as pipe:
                    pipe.incr(failures_key)
                    pipe.expire(failures_key, self.window_seconds)
                    results = await pipe.execute()
                count = int(results[0])
            else:
                count = int(await self._redis.incr(failures_key))
                if count == 1:
                    await self._redis.expire(failures_key, self.window_seconds)
            if count >= self.failure_threshold:
                open_until = time.time() + self.window_seconds
                await self._redis.set(open_until_key, str(open_until), ex=self.window_seconds)
                return "OPEN"
            return "CLOSED"
        except Exception:
            logger.warning(
                "Redis no disponible en Circuit Breaker record_failure; usando memoria local",
                extra={"event": "cb_redis_fallback", "vlm_backend": backend},
            )
            return self._memory_record_failure(backend)


@dataclass(frozen=True, slots=True)
class FinOpsBudgetStatus:
    """Resultado de evaluación de presupuesto FinOps por siniestro y día."""

    claim_spent_usd: Decimal
    daily_spent_usd: Decimal
    max_cost_per_claim_usd: Decimal
    daily_budget_usd: Decimal
    exceeded: bool
    downgrade_to_tier1: bool


class FinOpsBudgetTracker:
    """Control FinOps en Decimal (ROUND_HALF_UP) sobre PostgreSQL + Redis/memoria."""

    def __init__(
        self,
        *,
        redis_client: Redis | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._redis = redis_client
        self._settings = settings or get_settings()
        self._memory_claim_costs: dict[str, Decimal] = {}
        self._memory_daily_costs: dict[str, Decimal] = {}

    @staticmethod
    def _claim_key(tenant_id: UUID, claim_id: UUID) -> str:
        return f"finops:claim_cost_usd:{tenant_id}:{claim_id}:micros"

    @staticmethod
    def _daily_key(tenant_id: UUID, day_iso: str | None = None) -> str:
        day = day_iso or datetime.now(UTC).date().isoformat()
        return f"finops:daily_cost_usd:{tenant_id}:{day}:micros"

    async def _get_cached_decimal(
        self,
        key: str,
        memory_store: dict[str, Decimal],
    ) -> Decimal:
        if self._redis is None:
            return memory_store.get(key, _ZERO_USD)

        try:
            raw = await self._redis.get(key)
            if raw is None:
                return _ZERO_USD
            raw_micros = int(raw)
            return quantize_usd(Decimal(raw_micros) / _ONE_MILLION_DEC)
        except Exception:
            logger.warning(
                "Redis no disponible en FinOps _get_cached_decimal; usando memoria local",
                extra={"event": "finops_redis_fallback"},
            )
            return memory_store.get(key, _ZERO_USD)

    async def _increment_cached_decimal(
        self,
        key: str,
        delta: Decimal,
        ttl_seconds: int,
        memory_store: dict[str, Decimal],
    ) -> Decimal:
        clean_delta = quantize_usd(max(_ZERO_USD, delta))
        delta_micros = int((clean_delta * _ONE_MILLION_DEC).to_integral_value())
        if self._redis is None:
            updated = quantize_usd(memory_store.get(key, _ZERO_USD) + clean_delta)
            memory_store[key] = updated
            return updated

        try:
            if hasattr(self._redis, "pipeline"):
                async with self._redis.pipeline(transaction=True) as pipe:
                    pipe.incrby(key, delta_micros)
                    pipe.expire(key, ttl_seconds)
                    results = await pipe.execute()
                new_micros = int(results[0])
                return quantize_usd(Decimal(new_micros) / _ONE_MILLION_DEC)

            if hasattr(self._redis, "incrby"):
                new_micros = int(await self._redis.incrby(key, delta_micros))
                await self._redis.expire(key, ttl_seconds)
                return quantize_usd(Decimal(new_micros) / _ONE_MILLION_DEC)

            current_raw = await self._redis.get(key)
            current_micros = int(current_raw) if current_raw is not None else 0
            new_micros = current_micros + delta_micros
            await self._redis.set(key, str(new_micros), ex=ttl_seconds)
            return quantize_usd(Decimal(new_micros) / _ONE_MILLION_DEC)
        except Exception:
            logger.warning(
                "Redis no disponible en FinOps record_cost; usando memoria local",
                extra={"event": "finops_redis_fallback"},
            )
            updated = quantize_usd(memory_store.get(key, _ZERO_USD) + clean_delta)
            memory_store[key] = updated
            return updated

    async def check_budget(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        claim_id: UUID,
        requested_tier: Literal["TIER_1", "TIER_2"],
    ) -> FinOpsBudgetStatus:
        """Verifica gasto acumulado en BD y Redis/memoria sin subcontar."""
        now_utc = datetime.now(UTC)
        day_start_utc = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)

        claim_stmt = select(
            func.coalesce(
                func.sum(DictamenPericialIA.telemetry_estimated_cost_usd),
                _ZERO_USD,
            )
        ).where(
            DictamenPericialIA.tenant_id == tenant_id,
            DictamenPericialIA.siniestro_id == claim_id,
        )
        raw_db_claim_sum = (await db.execute(claim_stmt)).scalar_one()
        db_claim_spent = quantize_usd(Decimal(str(raw_db_claim_sum or 0)))

        daily_stmt = select(
            func.coalesce(
                func.sum(DictamenPericialIA.telemetry_estimated_cost_usd),
                _ZERO_USD,
            )
        ).where(
            DictamenPericialIA.tenant_id == tenant_id,
            DictamenPericialIA.created_at >= day_start_utc,
        )
        raw_db_daily_sum = (await db.execute(daily_stmt)).scalar_one()
        db_daily_spent = quantize_usd(Decimal(str(raw_db_daily_sum or 0)))

        claim_key = self._claim_key(tenant_id, claim_id)
        daily_key = self._daily_key(tenant_id, day_iso=now_utc.date().isoformat())
        cache_claim_spent = await self._get_cached_decimal(claim_key, self._memory_claim_costs)
        cache_daily_spent = await self._get_cached_decimal(daily_key, self._memory_daily_costs)

        claim_spent = max(db_claim_spent, cache_claim_spent)
        daily_spent = max(db_daily_spent, cache_daily_spent)
        max_claim = quantize_usd(self._settings.vlm_max_cost_per_claim_usd)
        max_daily = quantize_usd(self._settings.vlm_daily_budget_usd)

        exceeded = (claim_spent >= max_claim) or (daily_spent >= max_daily)
        downgrade_to_tier1 = (
            requested_tier == "TIER_2" and claim_spent >= _TIER2_DOWNGRADE_THRESHOLD_USD
        )

        return FinOpsBudgetStatus(
            claim_spent_usd=claim_spent,
            daily_spent_usd=daily_spent,
            max_cost_per_claim_usd=max_claim,
            daily_budget_usd=max_daily,
            exceeded=exceeded,
            downgrade_to_tier1=downgrade_to_tier1,
        )

    async def record_cost(
        self,
        tenant_id: UUID,
        claim_id: UUID,
        cost_usd: Decimal,
    ) -> None:
        """Incrementa contadores FinOps por siniestro (TTL 7d) y diario (TTL 24h)."""
        claim_key = self._claim_key(tenant_id, claim_id)
        daily_key = self._daily_key(tenant_id)
        await self._increment_cached_decimal(
            claim_key,
            cost_usd,
            _CLAIM_BUDGET_TTL_SECONDS,
            self._memory_claim_costs,
        )
        await self._increment_cached_decimal(
            daily_key,
            cost_usd,
            _DAILY_BUDGET_TTL_SECONDS,
            self._memory_daily_costs,
        )


def _resolve_provider_telemetry_meta(
    provider: VLMProviderInterface,
    tier: Literal["TIER_1", "TIER_2"],
    settings: Settings,
) -> tuple[str, VlmModelTier, str]:
    """Resuelve backend, enum VlmModelTier y nombre de modelo para telemetría degradada."""
    backend = provider.backend_name
    if backend == "mock":
        return backend, VlmModelTier.MOCK, getattr(provider, "model_name", "visio-mock-vlm-v1")
    if backend == "local_ollama":
        return backend, VlmModelTier.LOCAL_OLLAMA, settings.ollama_model
    if tier == "TIER_2":
        return backend, VlmModelTier.TIER_2_PRO_V25, settings.gemini_model_tier2
    return backend, VlmModelTier.TIER_1_FLASH_V25, settings.gemini_model_tier1


def _collect_claim_context(
    siniestro: Siniestro,
    *,
    include_budget_context: bool,
) -> tuple[
    str,
    tuple[PieceCode, ...],
    list[str],
    str | None,
    list[str],
    tuple[PieceCode, ...],
]:
    """Recopila contexto físico seguro de vehículo, presupuesto e inspección previa."""
    vehiculo = getattr(siniestro, "vehiculo", None)
    if vehiculo is not None:
        vehicle_parts = [vehiculo.marca, vehiculo.modelo]
        if vehiculo.version:
            vehicle_parts.append(vehiculo.version)
        vehicle_parts.append(str(vehiculo.anio))
        vehiculo_descripcion = " ".join(vehicle_parts)
        onboarding_photos = list(vehiculo.fotos_inspeccion_previa or [])
    else:
        vehiculo_descripcion = "Vehículo asegurado"
        onboarding_photos = []

    budget_hints: list[PieceCode] = []
    budget_descriptions: list[str] = []
    observaciones_taller: str | None = None

    if include_budget_context and siniestro.presupuestos:
        latest_budget = max(
            siniestro.presupuestos,
            key=lambda p: p.created_at or datetime.min.replace(tzinfo=UTC),
        )
        observaciones_taller = latest_budget.observaciones_taller
        for item in latest_budget.items:
            try:
                budget_hints.append(PieceCode(item.codigo_pieza))
            except ValueError:
                pass
            if item.descripcion_taller and item.descripcion_taller.strip():
                budget_descriptions.append(
                    f"{item.codigo_pieza}: {item.descripcion_taller.strip()}"
                )

    onboarding_notes: list[str] = []
    onboarding_preexisting: list[PieceCode] = []
    for foto_previa in onboarding_photos:
        if foto_previa.observaciones_alta and foto_previa.observaciones_alta.strip():
            onboarding_notes.append(foto_previa.observaciones_alta.strip())
        for entry in foto_previa.danos_preexistentes_json or []:
            raw_piece: Any = None
            if isinstance(entry, str):
                raw_piece = entry
            elif isinstance(entry, dict):
                raw_piece = entry.get("piece_id") or entry.get("codigo_pieza")
                obs = entry.get("observacion") or entry.get("observaciones")
                if isinstance(obs, str) and obs.strip():
                    onboarding_notes.append(obs.strip())
            if raw_piece:
                try:
                    onboarding_preexisting.append(PieceCode(str(raw_piece).strip().upper()))
                except ValueError:
                    continue

    return (
        vehiculo_descripcion,
        tuple(dict.fromkeys(budget_hints)),
        budget_descriptions,
        observaciones_taller,
        onboarding_notes,
        tuple(dict.fromkeys(onboarding_preexisting)),
    )


class VLMOrchestrator:
    """Orquestador resiliente de análisis perceptual con barrera USD 0, FinOps, CB y DLQ."""

    def __init__(
        self,
        *,
        settings: Settings,
        primary_provider: VLMProviderInterface,
        embedding_provider: EmbeddingProviderInterface,
        failover_provider: VLMProviderInterface | None = None,
        redis_client: Redis | None = None,
        retry_wait_multiplier: float = 1.0,
        max_retries: int = 3,
    ) -> None:
        self._settings = settings
        self._primary_provider = primary_provider
        self._embedding_provider = embedding_provider
        self._failover_provider = failover_provider
        self._redis = redis_client
        self._retry_wait_multiplier = retry_wait_multiplier
        self._max_retries = max_retries
        self.circuit_breaker = RedisCircuitBreaker(
            redis_client=redis_client,
            settings=settings,
        )
        self.budget_tracker = FinOpsBudgetTracker(
            redis_client=redis_client,
            settings=settings,
        )
        self.in_memory_dlq: deque[dict[str, Any]] = deque(maxlen=_IN_MEMORY_DLQ_MAXLEN)

    async def _invoke_provider_with_retry(
        self,
        provider: VLMProviderInterface,
        vlm_req: VLMAnalysisRequest,
    ) -> VLMProviderResult:
        """Invoca un proveedor VLM con hasta max_retries reintentos ante fallos transitorios."""
        async for attempt in AsyncRetrying(
            retry=retry_if_exception_type(VLMTransientError),
            stop=stop_after_attempt(1 + self._max_retries),
            wait=WaitExponentialFullJitter(multiplier=self._retry_wait_multiplier),
            reraise=True,
        ):
            with attempt:
                return await provider.analyze_damage(vlm_req)
        raise RuntimeError("Flujo de reintentos VLM finalizó sin resultado ni excepción.")

    async def _enqueue_dlq(
        self,
        *,
        siniestro: Siniestro,
        tenant_id: UUID,
        tier: Literal["TIER_1", "TIER_2"],
        reason: str,
        error_code: str,
        cb_state: Literal["CLOSED", "OPEN"],
        request_id: str,
    ) -> None:
        """Encola el siniestro fallido en dlq:vlm_failed y en respaldo in-memory sin PII."""
        dlq_entry: dict[str, Any] = {
            "dlq_id": str(uuid4()),
            "claim_id": str(siniestro.id),
            "tenant_id": str(tenant_id),
            "numero_siniestro": siniestro.numero_siniestro,
            "backend": self._primary_provider.backend_name,
            "tier": tier,
            "reason": reason,
            "error_code": error_code,
            "circuit_breaker_state": cb_state,
            "request_id": request_id,
            "sla_vencimiento_art56": siniestro.sla_vencimiento_art56.isoformat(),
            "failed_at_utc": datetime.now(UTC).isoformat(),
        }
        self.in_memory_dlq.append(dlq_entry)
        if self._redis is None:
            return

        try:
            await self._redis.rpush(DLQ_VLM_FAILED_KEY, json.dumps(dlq_entry))
        except Exception:
            logger.warning(
                "No se pudo encolar fallo VLM en Redis DLQ; preservado en memoria",
                extra={"event": "vlm_dlq_redis_fallback", "claim_id": str(siniestro.id)},
            )

    def _build_degraded_response(
        self,
        *,
        siniestro: Siniestro,
        fraud_screening: FraudAndDuplicateScreening,
        provider: VLMProviderInterface,
        tier: Literal["TIER_1", "TIER_2"],
        latency_ms: int,
        circuit_breaker_state: Literal["CLOSED", "OPEN"],
        degraded_reason: str,
    ) -> VisionDamageAssessmentResponse:
        backend, model_tier, model_name = _resolve_provider_telemetry_meta(
            provider, tier, self._settings
        )
        return VisionDamageAssessmentResponse(
            claim_id=siniestro.id,
            dictamen_id=None,
            claim_status=SiniestroEstado(siniestro.estado),
            ai_execution_telemetry=AiExecutionTelemetry(
                vlm_backend=backend,
                vlm_model_tier=model_tier,
                vlm_model_name=model_name,
                latency_ms=max(0, latency_ms),
                tokens_usage=TokensUsage(
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                ),
                estimated_cost_usd=_ZERO_USD,
                fallback_triggered=True,
                circuit_breaker_state=circuit_breaker_state,
                degraded_reason=degraded_reason,
            ),
            fraud_and_duplicate_screening=fraud_screening,
            detected_damages=[],
            requires_mechanical_pit_inspection=False,
        )

    async def _degrade_to_manual_with_dlq(
        self,
        *,
        db: AsyncSession,
        siniestro: Siniestro,
        tenant_id: UUID,
        duplicate_detected: bool,
        fraud_screening: FraudAndDuplicateScreening,
        tier: Literal["TIER_1", "TIER_2"],
        latency_ms: int,
        cb_state: Literal["CLOSED", "OPEN"],
        degraded_reason: str,
        error_code: str,
        request_id: str,
    ) -> VisionDamageAssessmentResponse:
        await self._enqueue_dlq(
            siniestro=siniestro,
            tenant_id=tenant_id,
            tier=tier,
            reason=degraded_reason,
            error_code=error_code,
            cb_state=cb_state,
            request_id=request_id,
        )
        siniestro.estado = (
            SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
            if duplicate_detected
            else SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
        )
        await db.commit()
        return self._build_degraded_response(
            siniestro=siniestro,
            fraud_screening=fraud_screening,
            provider=self._primary_provider,
            tier=tier,
            latency_ms=latency_ms,
            circuit_breaker_state=cb_state,
            degraded_reason=degraded_reason,
        )

    @staticmethod
    def _validate_claim_for_analysis(siniestro: Siniestro) -> list[FotoSiniestro]:
        """Valida máquina de estados del siniestro (409) y barrera forense CPU (422)."""
        current_state = SiniestroEstado(siniestro.estado)
        if current_state in _NON_REANALYZABLE_CLAIM_STATES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El siniestro en estado '{siniestro.estado}' no admite re-análisis VLM.",
            )

        valid_photos = sorted(
            [foto for foto in siniestro.fotos if bool(foto.validacion_forense_ok)],
            key=lambda foto: foto.server_timestamp_utc,
        )
        if not valid_photos:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="El siniestro no posee fotografías validadas por la barrera forense CPU.",
            )

        if current_state not in _ANALYZABLE_CLAIM_STATES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El siniestro en estado '{siniestro.estado}' no admite análisis VLM.",
            )
        return valid_photos

    async def analyze_claim_damage(
        self,
        *,
        db: AsyncSession,
        storage: StorageAdapter,
        siniestro: Siniestro,
        current_user: User,
        payload: AnalyzeDamageRequest,
        request_id: str = "-",
    ) -> VisionDamageAssessmentResponse:
        """Ejecuta el pipeline integral de percepción IA con resiliencia y control FinOps."""
        started = time.perf_counter()

        # 1. Máquina de estados + Barrera Forense Costo USD 0 + Lock pesimista anti-TOCTOU
        self._validate_claim_for_analysis(siniestro)
        await db.execute(
            select(Siniestro.id).where(Siniestro.id == siniestro.id).with_for_update()
        )
        scalar_cols = [attr.key for attr in Siniestro.__mapper__.column_attrs]
        await db.refresh(siniestro, attribute_names=scalar_cols)
        valid_photos = self._validate_claim_for_analysis(siniestro)

        # 2. Embeddings 768d + Screening Antifraude pgvector (EXC-03)
        try:
            screening = await compute_and_screen_claim_photos(
                db,
                storage,
                self._embedding_provider,
                siniestro,
                threshold=self._settings.fraud_cosine_threshold,
            )
        except StorageObjectNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No se encontró la evidencia fotográfica WebP requerida.",
            ) from exc
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Almacenamiento de evidencia temporalmente no disponible.",
            ) from exc
        except (ScreeningTimeoutError, SQLAlchemyError) as exc:
            is_timeout = isinstance(exc, ScreeningTimeoutError)
            error_code = "PGVECTOR_SCREENING_TIMEOUT" if is_timeout else "PGVECTOR_SCREENING_ERROR"
            logger.warning(
                "Fallo en screening antifraude pgvector; derivando a peritaje manual",
                extra={
                    "event": (
                        "pgvector_screening_timeout"
                        if is_timeout
                        else "pgvector_screening_error"
                    ),
                    "claim_id": str(siniestro.id),
                    "error_code": error_code,
                },
            )
            if not is_timeout:
                await db.rollback()
                await set_tenant_context(db, current_user.tenant_id)
                refetched = (
                    await db.execute(
                        select(Siniestro).where(
                            Siniestro.id == siniestro.id,
                            Siniestro.tenant_id == current_user.tenant_id,
                        )
                    )
                ).scalar_one_or_none()
                if refetched is not None:
                    siniestro = refetched

            elapsed_ms = int(round((time.perf_counter() - started) * 1000))
            cb_state = await self.circuit_breaker.get_state(self._primary_provider.backend_name)
            return await self._degrade_to_manual_with_dlq(
                db=db,
                siniestro=siniestro,
                tenant_id=current_user.tenant_id,
                duplicate_detected=False,
                fraud_screening=FraudAndDuplicateScreening(),
                tier="TIER_1",
                latency_ms=elapsed_ms,
                cb_state=cb_state,
                degraded_reason="PGVECTOR_SCREENING_TIMEOUT",
                error_code=error_code,
                request_id=request_id,
            )

        if screening.duplicate_detected:
            siniestro.flag_sospecha_fraude = True
            siniestro.twin_claim_id = screening.twin_claim_id

        fraud_screening = FraudAndDuplicateScreening(
            max_cosine_similarity=screening.max_cosine_similarity,
            duplicate_detected=screening.duplicate_detected,
            twin_claim_id=screening.twin_claim_id,
            matched_photo_id=screening.matched_photo_id,
        )

        # 3. Sanitización OWASP LLM01 + Ley 25.326 + Manifiesto de fotografías
        selected_photos = valid_photos[:_MAX_IMAGES_PER_REQUEST]
        (
            vehiculo_descripcion,
            budget_piece_hints,
            budget_descriptions,
            observaciones_taller,
            onboarding_notes,
            onboarding_preexisting_pieces,
        ) = _collect_claim_context(
            siniestro,
            include_budget_context=payload.include_budget_context,
        )

        prompt_bundle = build_sanitized_vlm_prompt(
            claim_number=siniestro.numero_siniestro,
            vehiculo_descripcion=vehiculo_descripcion,
            relato_denuncia=siniestro.relato_denuncia,
            observaciones_taller=observaciones_taller,
            budget_descriptions=budget_descriptions,
            onboarding_notes=onboarding_notes,
            photo_manifest=[(str(foto.id), foto.angulo) for foto in selected_photos],
        )
        if prompt_bundle.injection_detected:
            logger.warning(
                "Patrón de prompt injection neutralizado en contexto de siniestro",
                extra={
                    "event": "vlm_prompt_injection_neutralized",
                    "claim_id": str(siniestro.id),
                    "patterns_count": len(prompt_bundle.detected_patterns),
                },
            )

        # 4. Selección inicial de Tier + Chequeo FinOps (USD 0.025/siniestro y techo diario)
        requested_tier: Literal["TIER_1", "TIER_2"] = payload.force_tier or (
            "TIER_2" if (len(valid_photos) >= 4 or len(budget_piece_hints) >= 5) else "TIER_1"
        )
        budget_status = await self.budget_tracker.check_budget(
            db,
            tenant_id=current_user.tenant_id,
            claim_id=siniestro.id,
            requested_tier=requested_tier,
        )
        if budget_status.exceeded:
            siniestro.estado = (
                SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
                if screening.duplicate_detected
                else SiniestroEstado.DERIVADO_PERITAJE_MANUAL.value
            )
            await db.commit()
            elapsed_ms = int(round((time.perf_counter() - started) * 1000))
            return self._build_degraded_response(
                siniestro=siniestro,
                fraud_screening=fraud_screening,
                provider=self._primary_provider,
                tier=requested_tier,
                latency_ms=elapsed_ms,
                circuit_breaker_state="CLOSED",
                degraded_reason="EXCESO_CUOTA_TOKENS",
            )

        # 5. Degradación FinOps Tier 2 -> Tier 1 si corresponde
        tier: Literal["TIER_1", "TIER_2"] = (
            "TIER_1"
            if (requested_tier == "TIER_2" and budget_status.downgrade_to_tier1)
            else requested_tier
        )

        # 6. Carga de WebP 1024x1024 anonimizados (hasta 6 fotos válidas)
        image_inputs: list[VLMImageInput] = []
        for foto in selected_photos:
            try:
                retrieved = await storage.get_webp(foto.s3_key_webp_1024)
            except StorageObjectNotFoundError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="No se encontró la evidencia fotográfica WebP requerida.",
                ) from exc
            except StorageError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Almacenamiento de evidencia temporalmente no disponible.",
                ) from exc
            image_inputs.append(
                VLMImageInput(
                    foto_id=foto.id,
                    angulo=foto.angulo,
                    webp_bytes=retrieved.data,
                    mime_type="image/webp",
                )
            )

        vlm_req = VLMAnalysisRequest(
            claim_id=siniestro.id,
            prompt_bundle=prompt_bundle,
            images=tuple(image_inputs),
            tier=tier,
            budget_piece_hints=budget_piece_hints,
            onboarding_preexisting_pieces=onboarding_preexisting_pieces,
            relato_lower_hints=siniestro.relato_denuncia.lower(),
        )

        # 7. Ejecución resiliente (Circuit Breaker + tenacity max 3 reintentos + Failover + DLQ)
        cb_state = await self.circuit_breaker.get_state(self._primary_provider.backend_name)
        fallback_triggered = False
        final_cb_state: Literal["CLOSED", "OPEN"] = cb_state
        degraded_reason: str | None = None
        provider_result: VLMProviderResult | None = None

        if cb_state == "OPEN":
            if self._failover_provider is not None and payload.prefer_failover:
                try:
                    provider_result = await self._invoke_provider_with_retry(
                        self._failover_provider, vlm_req
                    )
                    fallback_triggered = True
                    final_cb_state = "OPEN"
                    degraded_reason = "CIRCUIT_BREAKER_OPEN"
                except VLMProviderError as failover_exc:
                    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
                    return await self._degrade_to_manual_with_dlq(
                        db=db,
                        siniestro=siniestro,
                        tenant_id=current_user.tenant_id,
                        duplicate_detected=screening.duplicate_detected,
                        fraud_screening=fraud_screening,
                        tier=tier,
                        latency_ms=elapsed_ms,
                        cb_state="OPEN",
                        degraded_reason="CIRCUIT_BREAKER_OPEN",
                        error_code=failover_exc.code,
                        request_id=request_id,
                    )
            else:
                elapsed_ms = int(round((time.perf_counter() - started) * 1000))
                return await self._degrade_to_manual_with_dlq(
                    db=db,
                    siniestro=siniestro,
                    tenant_id=current_user.tenant_id,
                    duplicate_detected=screening.duplicate_detected,
                    fraud_screening=fraud_screening,
                    tier=tier,
                    latency_ms=elapsed_ms,
                    cb_state="OPEN",
                    degraded_reason="CIRCUIT_BREAKER_OPEN",
                    error_code="CIRCUIT_BREAKER_OPEN",
                    request_id=request_id,
                )
        else:
            try:
                provider_result = await self._invoke_provider_with_retry(
                    self._primary_provider, vlm_req
                )
                await self.circuit_breaker.record_success(self._primary_provider.backend_name)
                final_cb_state = "CLOSED"
            except VLMProviderError as primary_exc:
                new_cb_state = await self.circuit_breaker.record_failure(
                    self._primary_provider.backend_name
                )
                final_cb_state = new_cb_state
                if self._failover_provider is not None and payload.prefer_failover:
                    try:
                        provider_result = await self._invoke_provider_with_retry(
                            self._failover_provider, vlm_req
                        )
                        fallback_triggered = True
                        degraded_reason = (
                            "CIRCUIT_BREAKER_OPEN"
                            if new_cb_state == "OPEN"
                            else "VLM_PRIMARY_FAILOVER"
                        )
                    except VLMProviderError as failover_exc:
                        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
                        return await self._degrade_to_manual_with_dlq(
                            db=db,
                            siniestro=siniestro,
                            tenant_id=current_user.tenant_id,
                            duplicate_detected=screening.duplicate_detected,
                            fraud_screening=fraud_screening,
                            tier=tier,
                            latency_ms=elapsed_ms,
                            cb_state=new_cb_state,
                            degraded_reason=(
                                "CIRCUIT_BREAKER_OPEN"
                                if new_cb_state == "OPEN"
                                else "VLM_UNAVAILABLE_DLQ"
                            ),
                            error_code=failover_exc.code,
                            request_id=request_id,
                        )
                else:
                    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
                    return await self._degrade_to_manual_with_dlq(
                        db=db,
                        siniestro=siniestro,
                        tenant_id=current_user.tenant_id,
                        duplicate_detected=screening.duplicate_detected,
                        fraud_screening=fraud_screening,
                        tier=tier,
                        latency_ms=elapsed_ms,
                        cb_state=new_cb_state,
                        degraded_reason=(
                            "CIRCUIT_BREAKER_OPEN"
                            if new_cb_state == "OPEN"
                            else "VLM_UNAVAILABLE_DLQ"
                        ),
                        error_code=primary_exc.code,
                        request_id=request_id,
                    )

        if provider_result is None:  # pragma: no cover - defensa de invariante
            raise RuntimeError("El flujo VLM no produjo resultado ni degradación controlada.")

        # 8. Post-procesamiento Determinístico + Persistencia ACID
        preexisting_set = set(onboarding_preexisting_pieces)
        selected_photo_specs = [(foto.id, foto.angulo) for foto in selected_photos]
        valid_photo_ids = {foto.id for foto in selected_photos}
        default_foto_id = selected_photos[0].id

        processed_damages: list[DetectedDamageItem] = []
        for item in provider_result.perception.detected_damages:
            resolved_foto_id = (
                item.foto_siniestro_id
                if (
                    item.foto_siniestro_id is not None
                    and item.foto_siniestro_id in valid_photo_ids
                )
                else (
                    resolve_foto_id_for_piece(item.piece_id, selected_photo_specs)
                    or default_foto_id
                )
            )
            is_preexisting = (
                item.preexistence_check.present_in_onboarding_photos
                or item.piece_id in preexisting_set
            )
            processed_damages.append(
                item.model_copy(
                    update={
                        "foto_siniestro_id": resolved_foto_id,
                        "preexistence_check": PreexistenceCheck(
                            present_in_onboarding_photos=is_preexisting
                        ),
                    }
                )
            )

        requires_pit = bool(provider_result.perception.requires_mechanical_pit_inspection)
        if requires_pit:
            siniestro.flag_requiere_fosa_mecanica = True

        dictamen = DictamenPericialIA(
            tenant_id=current_user.tenant_id,
            siniestro_id=siniestro.id,
            vlm_backend=provider_result.vlm_backend,
            vlm_model_tier=provider_result.vlm_model_tier.value,
            vlm_model_name=provider_result.vlm_model_name,
            latency_ms=provider_result.latency_ms,
            prompt_tokens=provider_result.tokens_usage.prompt_tokens,
            completion_tokens=provider_result.tokens_usage.completion_tokens,
            total_tokens=provider_result.tokens_usage.total_tokens,
            telemetry_estimated_cost_usd=provider_result.estimated_cost_usd,
            max_cosine_similarity=screening.max_cosine_similarity,
            duplicate_detected=screening.duplicate_detected,
            twin_claim_id=screening.twin_claim_id,
            raw_structured_response_json=provider_result.perception.model_dump(mode="json"),
        )
        db.add(dictamen)
        await db.flush()

        for item in processed_damages:
            db.add(
                DeteccionPiezaIA(
                    tenant_id=current_user.tenant_id,
                    dictamen_id=dictamen.id,
                    foto_siniestro_id=item.foto_siniestro_id,
                    codigo_pieza=item.piece_id.value,
                    display_name=item.display_name,
                    severidad_fisica=item.physical_severity.value,
                    accion_tecnica_prescrita=item.technical_action_prescribed.value,
                    requiere_reemplazo=item.requires_piece_replacement,
                    bounding_box_normalized=list(item.bounding_box_normalized),
                    presente_en_inspeccion_previa=item.preexistence_check.present_in_onboarding_photos,
                    confianza_perceptual=item.confidence,
                    notas_fisicas=item.physical_notes,
                )
            )

        siniestro.estado = (
            SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
            if screening.duplicate_detected
            else SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value
        )

        await self.budget_tracker.record_cost(
            current_user.tenant_id,
            siniestro.id,
            provider_result.estimated_cost_usd,
        )
        await db.commit()

        return VisionDamageAssessmentResponse(
            claim_id=siniestro.id,
            dictamen_id=dictamen.id,
            claim_status=SiniestroEstado(siniestro.estado),
            ai_execution_telemetry=AiExecutionTelemetry(
                vlm_backend=provider_result.vlm_backend,
                vlm_model_tier=provider_result.vlm_model_tier,
                vlm_model_name=provider_result.vlm_model_name,
                latency_ms=provider_result.latency_ms,
                tokens_usage=provider_result.tokens_usage,
                estimated_cost_usd=provider_result.estimated_cost_usd,
                fallback_triggered=fallback_triggered,
                circuit_breaker_state=final_cb_state,
                degraded_reason=degraded_reason,
            ),
            fraud_and_duplicate_screening=fraud_screening,
            detected_damages=processed_damages,
            requires_mechanical_pit_inspection=requires_pit,
        )


def create_vlm_orchestrator(
    *,
    settings: Settings | None = None,
    primary_provider: VLMProviderInterface | None = None,
    embedding_provider: EmbeddingProviderInterface | None = None,
    failover_provider: VLMProviderInterface | None = None,
    redis_client: Redis | None = None,
    retry_wait_multiplier: float = 1.0,
    max_retries: int = 3,
) -> VLMOrchestrator:
    """Construye un VLMOrchestrator configurado desde Settings y dependencias opcionales."""
    effective_settings = settings or get_settings()
    if primary_provider is None:
        from app.services.vlm import create_vlm_provider

        primary_provider = create_vlm_provider(effective_settings)
    if embedding_provider is None:
        embedding_provider = create_embedding_provider(effective_settings)

    return VLMOrchestrator(
        settings=effective_settings,
        primary_provider=primary_provider,
        embedding_provider=embedding_provider,
        failover_provider=failover_provider,
        redis_client=redis_client,
        retry_wait_multiplier=retry_wait_multiplier,
        max_retries=max_retries,
    )


def get_vlm_orchestrator(request: Request) -> VLMOrchestrator:
    """Dependencia FastAPI que resuelve el VLMOrchestrator desde app.state."""
    orchestrator: VLMOrchestrator | None = getattr(request.app.state, "vlm_orchestrator", None)
    if orchestrator is None:
        settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
        primary_provider: VLMProviderInterface | None = getattr(
            request.app.state, "vlm_provider", None
        )
        embedding_provider: EmbeddingProviderInterface | None = getattr(
            request.app.state, "embedding_provider", None
        )
        redis_client: Redis | None = getattr(request.app.state, "redis_client", None)
        orchestrator = create_vlm_orchestrator(
            settings=settings,
            primary_provider=primary_provider,
            embedding_provider=embedding_provider,
            redis_client=redis_client,
        )
        request.app.state.vlm_orchestrator = orchestrator
    return orchestrator
