"""Endpoint de healthcheck verificando conectividad real a Postgres+pgvector y Redis."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class HealthCheckResponse(BaseModel):
    """Contrato tipado de respuesta para GET /v1/health."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "degraded"]
    service: str
    environment: str
    version: str
    postgres: bool
    postgres_pgvector: bool
    pgvector_extension_installed: bool
    pgvector_extension_available: bool
    redis: bool
    llm_backend: str
    timestamp_utc: str


async def check_postgres_pgvector(
    engine: AsyncEngine | None,
    timeout: float,
) -> tuple[bool, bool, bool]:
    """Verifica conectividad SQL de solo lectura y disponibilidad de la extensión pgvector."""
    if engine is None:
        return False, False, False

    async def _probe() -> tuple[bool, bool, bool]:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT
                            EXISTS(
                                SELECT 1 FROM pg_extension WHERE extname = 'vector'
                            ) AS installed,
                            EXISTS(
                                SELECT 1 FROM pg_available_extensions WHERE name = 'vector'
                            ) AS available
                        """
                    )
                )
            ).one()
            return True, bool(row.installed), bool(row.available)

    try:
        return await asyncio.wait_for(_probe(), timeout=timeout)
    except Exception as exc:
        logger.warning(
            "Fallo en chequeo de PostgreSQL/pgvector (%s)",
            type(exc).__name__,
            extra={"event": "healthcheck_postgres_failed", "error_code": "POSTGRES_UNAVAILABLE"},
        )
        return False, False, False


async def check_redis(redis_client: Redis | None, timeout: float) -> bool:
    """Verifica conectividad a Redis mediante PING con timeout acotado."""
    if redis_client is None:
        return False

    try:
        pong = await asyncio.wait_for(redis_client.ping(), timeout=timeout)
        return bool(pong)
    except Exception as exc:
        logger.warning(
            "Fallo en chequeo de Redis (%s)",
            type(exc).__name__,
            extra={"event": "healthcheck_redis_failed", "error_code": "REDIS_UNAVAILABLE"},
        )
        return False


@router.get(
    "/health",
    response_model=HealthCheckResponse,
    responses={
        status.HTTP_200_OK: {"model": HealthCheckResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthCheckResponse},
    },
    summary="Healthcheck del servicio y dependencias críticas",
)
async def get_health(request: Request) -> JSONResponse:
    """Verifica conectividad real a PostgreSQL+pgvector y Redis."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    db_engine: AsyncEngine | None = getattr(request.app.state, "db_engine", None)
    redis_client: Redis | None = getattr(request.app.state, "redis_client", None)

    (pg_ok, pgv_installed, pgv_available), redis_ok = await asyncio.gather(
        check_postgres_pgvector(db_engine, timeout=settings.healthcheck_timeout_seconds),
        check_redis(redis_client, timeout=settings.healthcheck_timeout_seconds),
    )

    pg_pgvector_ok = pg_ok and (pgv_installed or pgv_available)
    all_ok = pg_pgvector_ok and redis_ok
    http_status = status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE

    payload = HealthCheckResponse(
        status="ok" if all_ok else "degraded",
        service=settings.app_name,
        environment=settings.app_env,
        version=settings.app_version,
        postgres=pg_ok,
        postgres_pgvector=pg_pgvector_ok,
        pgvector_extension_installed=pgv_installed,
        pgvector_extension_available=pgv_available,
        redis=redis_ok,
        llm_backend=settings.llm_backend,
        timestamp_utc=datetime.now(UTC).isoformat(),
    )
    return JSONResponse(status_code=http_status, content=payload.model_dump())
