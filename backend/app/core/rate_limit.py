"""Rate limiting OWASP API4 en Redis con ventana fija atómica y fallback en memoria."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import math
import re
import time
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_SAFE_KEY_PART_RE = re.compile(r"[^A-Za-z0-9._-]")
_MAX_IN_MEMORY_KEYS = 10_000

_REDIS_FIXED_WINDOW_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
    ttl = tonumber(ARGV[1])
end
return {current, ttl}
"""


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Resultado de evaluación de cuota para una clave y ventana temporal."""

    allowed: bool
    scope: str
    limit: int
    remaining: int
    reset_after_seconds: int
    backend: Literal["redis", "memory", "disabled"]

    def to_headers(self) -> dict[str, str]:
        """Devuelve cabeceras HTTP estándar de cuota y Retry-After cuando aplica."""
        headers: dict[str, str] = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
            "X-RateLimit-Reset": str(max(1, self.reset_after_seconds)),
        }
        if not self.allowed:
            headers["Retry-After"] = str(max(1, self.reset_after_seconds))
        return headers


class RateLimitExceededError(Exception):
    """Excepción de aplicación al exceder una cuota de rate limiting (HTTP 429)."""

    def __init__(
        self,
        *,
        scope: str,
        limit: int,
        window_seconds: int,
        retry_after_seconds: int,
        message: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.scope = scope
        self.limit = limit
        self.window_seconds = window_seconds
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        self.message = message or (
            f"Demasiadas solicitudes. Esperá {self.retry_after_seconds} segundos "
            "antes de volver a intentar."
        )
        self.headers = headers or {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(self.retry_after_seconds),
            "Retry-After": str(self.retry_after_seconds),
        }
        super().__init__(self.message)


class _InMemoryRateLimitStore:
    """Almacén fallback acotado por clave en memoria cuando Redis no está disponible."""

    def __init__(self, max_keys: int = _MAX_IN_MEMORY_KEYS) -> None:
        self._max_keys = max(100, int(max_keys))
        self._entries: dict[str, tuple[int, float]] = {}

    def _prune_expired(self, now: float) -> None:
        expired = [key for key, (_, expires_at) in self._entries.items() if expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)

        if len(self._entries) >= self._max_keys:
            # Descarta las entradas más próximas a vencer para acotar RAM en free-tier.
            sorted_keys = sorted(self._entries.items(), key=lambda item: item[1][1])
            excess = len(self._entries) - self._max_keys + 1
            for key, _ in sorted_keys[:excess]:
                self._entries.pop(key, None)

    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[int, int]:
        now = time.monotonic()
        entry = self._entries.get(key)
        if entry is None or entry[1] <= now:
            if entry is None and len(self._entries) >= self._max_keys:
                self._prune_expired(now)
            expires_at = now + float(window_seconds)
            self._entries[key] = (1, expires_at)
            return 1, max(1, int(window_seconds))

        count = entry[0] + 1
        expires_at = entry[1]
        self._entries[key] = (count, expires_at)
        ttl = max(1, int(math.ceil(expires_at - now)))
        return count, ttl

    def peek(self, key: str, window_seconds: int) -> tuple[int, int]:
        now = time.monotonic()
        entry = self._entries.get(key)
        if entry is None or entry[1] <= now:
            if entry is not None:
                self._entries.pop(key, None)
            return 0, max(1, int(window_seconds))
        ttl = max(1, int(math.ceil(entry[1] - now)))
        return entry[0], ttl


def _sanitize_key_part(raw: str, *, fallback: str = "anon", max_len: int = 64) -> str:
    cleaned = _SAFE_KEY_PART_RE.sub("_", raw.strip())
    cleaned = cleaned.strip("._-")
    if not cleaned:
        return fallback
    return cleaned[:max_len]


def _normalize_ip_candidate(raw: str) -> str | None:
    candidate = raw.strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def extract_client_ip(request: Request, settings: Settings) -> str:
    """Extrae la IP cliente respetando proxy headers solo cuando está habilitado."""
    if settings.rate_limit_trust_proxy_headers:
        forwarded_for = request.headers.get("X-Forwarded-For", "")
        if forwarded_for:
            first_hop = forwarded_for.split(",", maxsplit=1)[0]
            parsed = _normalize_ip_candidate(first_hop)
            if parsed is not None:
                return _sanitize_key_part(parsed, fallback="unknown")
        real_ip = request.headers.get("X-Real-IP", "")
        if real_ip:
            parsed = _normalize_ip_candidate(real_ip)
            if parsed is not None:
                return _sanitize_key_part(parsed, fallback="unknown")

    host = request.client.host if request.client and request.client.host else "unknown"
    parsed_host = _normalize_ip_candidate(host)
    if parsed_host is not None:
        return _sanitize_key_part(parsed_host, fallback="unknown")
    return _sanitize_key_part(host, fallback="unknown")


def hash_identifier(value: str) -> str:
    """Genera un digest corto SHA-256 sin exponer PII en claves Redis."""
    normalized = value.strip().lower().encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()[:16]


def _record_request_decision(request: Request | None, decision: RateLimitDecision) -> None:
    if request is None or decision.backend == "disabled":
        return
    current: RateLimitDecision | None = getattr(request.state, "rate_limit_decision", None)
    if current is None:
        request.state.rate_limit_decision = decision
        return
    if not decision.allowed or (current.allowed and decision.remaining <= current.remaining):
        request.state.rate_limit_decision = decision


class RedisRateLimiter:
    """Evaluador de rate limiting distribuido en Redis con degradación segura a memoria."""

    def __init__(self, settings: Settings, redis_client: Redis | None = None) -> None:
        self._settings = settings
        self._redis = redis_client
        self._memory = _InMemoryRateLimitStore()

    def _build_key(self, scope: str, identifier: str) -> str:
        prefix = _sanitize_key_part(self._settings.rate_limit_key_prefix, fallback="visio_rl")
        safe_scope = _sanitize_key_part(scope, fallback="default")
        safe_id = _sanitize_key_part(identifier, fallback="anon")
        return f"{prefix}:{safe_scope}:{safe_id}"

    @staticmethod
    def _build_decision(
        *,
        scope: str,
        count: int,
        limit: int,
        ttl_seconds: int,
        backend: Literal["redis", "memory"],
    ) -> RateLimitDecision:
        allowed = count <= limit
        remaining = max(0, limit - count)
        return RateLimitDecision(
            allowed=allowed,
            scope=scope,
            limit=limit,
            remaining=remaining,
            reset_after_seconds=max(1, int(ttl_seconds)),
            backend=backend,
        )

    async def check(
        self,
        *,
        scope: str,
        identifier: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        """Incrementa el contador de la ventana y devuelve la decisión de cuota."""
        safe_limit = max(1, int(limit))
        safe_window = max(1, int(window_seconds))
        if not self._settings.rate_limit_enabled:
            return RateLimitDecision(
                allowed=True,
                scope=scope,
                limit=safe_limit,
                remaining=safe_limit,
                reset_after_seconds=safe_window,
                backend="disabled",
            )

        key = self._build_key(scope, identifier)
        if self._redis is not None:
            try:
                raw_res = await self._redis.eval(
                    _REDIS_FIXED_WINDOW_LUA,
                    1,
                    key,
                    str(safe_window),
                )
                count = int(raw_res[0])
                ttl = int(raw_res[1]) if int(raw_res[1]) > 0 else safe_window
                return self._build_decision(
                    scope=scope,
                    count=count,
                    limit=safe_limit,
                    ttl_seconds=ttl,
                    backend="redis",
                )
            except (RedisError, OSError, TimeoutError, ValueError, TypeError, IndexError) as exc:
                logger.warning(
                    "Rate limiter Redis no disponible; usando fallback en memoria (%s)",
                    type(exc).__name__,
                    extra={
                        "event": "rate_limit_redis_fallback",
                        "rate_limit_scope": scope,
                        "rate_limit_backend": "memory",
                    },
                )

        count, ttl = self._memory.hit(key, safe_limit, safe_window)
        return self._build_decision(
            scope=scope,
            count=count,
            limit=safe_limit,
            ttl_seconds=ttl,
            backend="memory",
        )

    async def peek(
        self,
        *,
        scope: str,
        identifier: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        """Consulta el contador actual sin incrementar la cuota."""
        safe_limit = max(1, int(limit))
        safe_window = max(1, int(window_seconds))
        if not self._settings.rate_limit_enabled:
            return RateLimitDecision(
                allowed=True,
                scope=scope,
                limit=safe_limit,
                remaining=safe_limit,
                reset_after_seconds=safe_window,
                backend="disabled",
            )

        key = self._build_key(scope, identifier)
        if self._redis is not None:
            try:
                raw_count = await self._redis.get(key)
                if raw_count is None:
                    return self._build_decision(
                        scope=scope,
                        count=0,
                        limit=safe_limit,
                        ttl_seconds=safe_window,
                        backend="redis",
                    )
                count = int(raw_count)
                raw_ttl = await self._redis.ttl(key)
                ttl = int(raw_ttl) if raw_ttl is not None and int(raw_ttl) > 0 else safe_window
                return self._build_decision(
                    scope=scope,
                    count=count,
                    limit=safe_limit,
                    ttl_seconds=ttl,
                    backend="redis",
                )
            except (RedisError, OSError, TimeoutError, ValueError, TypeError) as exc:
                logger.warning(
                    "Rate limiter Redis no disponible en peek; usando fallback en memoria (%s)",
                    type(exc).__name__,
                    extra={
                        "event": "rate_limit_redis_fallback",
                        "rate_limit_scope": scope,
                        "rate_limit_backend": "memory",
                    },
                )

        count, ttl = self._memory.peek(key, safe_window)
        return self._build_decision(
            scope=scope,
            count=count,
            limit=safe_limit,
            ttl_seconds=ttl,
            backend="memory",
        )

    async def enforce(
        self,
        *,
        scope: str,
        identifier: str,
        limit: int,
        window_seconds: int,
        request: Request | None = None,
    ) -> RateLimitDecision:
        """Evalúa cuota e interrumpe con RateLimitExceededError (HTTP 429) si se excede."""
        decision = await self.check(
            scope=scope,
            identifier=identifier,
            limit=limit,
            window_seconds=window_seconds,
        )
        _record_request_decision(request, decision)
        if not decision.allowed:
            client_ip = (
                extract_client_ip(request, self._settings) if request is not None else "-"
            )
            logger.warning(
                "Cuota de rate limiting excedida en scope %s",
                scope,
                extra={
                    "event": "rate_limit_exceeded",
                    "rate_limit_scope": scope,
                    "retry_after_seconds": decision.reset_after_seconds,
                    "rate_limit_backend": decision.backend,
                    "client_ip": client_ip,
                },
            )
            raise RateLimitExceededError(
                scope=scope,
                limit=decision.limit,
                window_seconds=window_seconds,
                retry_after_seconds=decision.reset_after_seconds,
                headers=decision.to_headers(),
            )
        return decision

    async def ensure_not_blocked(
        self,
        *,
        scope: str,
        identifier: str,
        limit: int,
        window_seconds: int,
        request: Request | None = None,
    ) -> RateLimitDecision:
        """Verifica si la cuota ya está agotada sin incrementar el contador."""
        decision = await self.peek(
            scope=scope,
            identifier=identifier,
            limit=limit,
            window_seconds=window_seconds,
        )
        # Cuando el contador actual iguala o supera el límite, bloquea nuevos intentos.
        blocked = (
            self._settings.rate_limit_enabled
            and (decision.limit - decision.remaining) >= decision.limit
        )
        if blocked:
            blocked_decision = RateLimitDecision(
                allowed=False,
                scope=decision.scope,
                limit=decision.limit,
                remaining=0,
                reset_after_seconds=decision.reset_after_seconds,
                backend=decision.backend,
            )
            _record_request_decision(request, blocked_decision)
            client_ip = (
                extract_client_ip(request, self._settings) if request is not None else "-"
            )
            logger.warning(
                "Solicitud bloqueada por cuota agotada en scope %s",
                scope,
                extra={
                    "event": "rate_limit_exceeded",
                    "rate_limit_scope": scope,
                    "retry_after_seconds": blocked_decision.reset_after_seconds,
                    "rate_limit_backend": blocked_decision.backend,
                    "client_ip": client_ip,
                },
            )
            raise RateLimitExceededError(
                scope=scope,
                limit=blocked_decision.limit,
                window_seconds=window_seconds,
                retry_after_seconds=blocked_decision.reset_after_seconds,
                headers=blocked_decision.to_headers(),
            )
        return decision


def create_rate_limiter(
    settings: Settings | None = None,
    redis_client: Redis | None = None,
) -> RedisRateLimiter:
    """Construye una instancia de RedisRateLimiter con configuración 12-Factor."""
    cfg = settings or get_settings()
    return RedisRateLimiter(settings=cfg, redis_client=redis_client)


def get_rate_limiter(request: Request) -> RedisRateLimiter:
    """Obtiene el RedisRateLimiter desde app.state o lo inicializa en modo lazy."""
    limiter: RedisRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is not None:
        return limiter
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    redis_client: Redis | None = getattr(request.app.state, "redis_client", None)
    limiter = create_rate_limiter(settings=settings, redis_client=redis_client)
    request.app.state.rate_limiter = limiter
    return limiter


async def enforce_ip_rate_limit(
    request: Request,
    *,
    scope: str,
    limit: int,
    window_seconds: int = 60,
) -> RateLimitDecision:
    """Aplica rate limiting por dirección IP sobre la solicitud entrante."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    limiter = get_rate_limiter(request)
    client_ip = extract_client_ip(request, settings)
    return await limiter.enforce(
        scope=scope,
        identifier=client_ip,
        limit=limit,
        window_seconds=window_seconds,
        request=request,
    )


async def enforce_user_rate_limit(
    request: Request,
    *,
    user_id: UUID | str,
    scope: str,
    limit: int,
    window_seconds: int = 60,
) -> RateLimitDecision:
    """Aplica rate limiting por usuario autenticado sobre un endpoint protegido."""
    limiter = get_rate_limiter(request)
    return await limiter.enforce(
        scope=scope,
        identifier=str(user_id),
        limit=limit,
        window_seconds=window_seconds,
        request=request,
    )
