"""Aplicación FastAPI principal con middlewares OWASP, logs JSON y manejo seguro de errores."""

import logging
import re
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from redis.asyncio import Redis
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.core.logging import configure_logging, get_request_id, request_id_ctx
from app.services.embeddings import create_embedding_provider
from app.services.forensics import ForensicsError, create_forensics_pipeline
from app.services.settlement_engine import SettlementError
from app.services.storage import create_storage_adapter
from app.services.vlm import create_vlm_orchestrator, create_vlm_provider

logger = logging.getLogger(__name__)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
_DOCS_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' https://cdn.jsdelivr.net; "
    "frame-ancestors 'none'"
)
_API_CSP = "default-src 'none'; frame-ancestors 'none'"


def _resolve_request_id(request: Request) -> str:
    """Devuelve un X-Request-ID entrante válido o genera uno nuevo."""
    incoming = request.headers.get("X-Request-ID", "").strip()
    if incoming and _SAFE_REQUEST_ID_RE.match(incoming):
        return incoming
    return uuid4().hex


def _apply_security_headers(response: Response, path: str, request_id: str) -> Response:
    """Inyecta X-Request-ID y cabeceras HTTP de seguridad OWASP en la respuesta."""
    is_docs = any(path == p or path.startswith(f"{p}/") for p in _DOCS_PATHS)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = _DOCS_CSP if is_docs else _API_CSP
    return response


def _build_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    path: str,
    details: Any = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Construye respuesta JSON de error sin exponer stack traces ni detalles internos."""
    error_body: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if details is not None:
        error_body["details"] = details
    response = JSONResponse(
        status_code=status_code,
        content={"error": error_body},
        headers=dict(headers) if headers else None,
    )
    return _apply_security_headers(response, path=path, request_id=request_id)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Inicializa y cierra conexiones async de PostgreSQL y Redis."""
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    configure_logging(settings.log_level)

    db_engine = create_db_engine(settings)
    db_session_factory = create_session_factory(db_engine)
    redis_client = Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=settings.healthcheck_timeout_seconds,
        socket_timeout=settings.healthcheck_timeout_seconds,
    )

    app.state.settings = settings
    app.state.db_engine = db_engine
    app.state.db_session_factory = db_session_factory
    app.state.redis_client = redis_client
    app.state.storage_adapter = create_storage_adapter(settings)
    app.state.forensics_pipeline = create_forensics_pipeline(settings)
    app.state.embedding_provider = create_embedding_provider(settings)
    app.state.vlm_provider = create_vlm_provider(settings)
    app.state.vlm_orchestrator = create_vlm_orchestrator(
        settings=settings,
        primary_provider=app.state.vlm_provider,
        embedding_provider=app.state.embedding_provider,
        redis_client=redis_client,
    )

    logger.info(
        "Backend VisioPeritaje IA inicializado",
        extra={"event": "app_startup"},
    )
    try:
        yield
    finally:
        await redis_client.aclose()
        await db_engine.dispose()
        logger.info(
            "Backend VisioPeritaje IA detenido",
            extra={"event": "app_shutdown"},
        )


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Crea y configura la instancia FastAPI."""
    settings = settings_override or get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="API de peritaje vehicular por visión artificial y liquidación determinística.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    application.state.settings = settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Evidence-SHA256"],
    )

    @application.middleware("http")
    async def request_context_and_security_middleware(request: Request, call_next: Any) -> Response:
        req_id = _resolve_request_id(request)
        request.state.request_id = req_id
        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        try:
            response = await call_next(request)
            status_code = response.status_code
            return _apply_security_headers(response, path=request.url.path, request_id=req_id)
        finally:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            client_ip = request.client.host if request.client else "-"
            logger.info(
                "HTTP request processed",
                extra={
                    "event": "http_request",
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "latency_ms": latency_ms,
                    "client_ip": client_ip,
                },
            )
            request_id_ctx.reset(token)

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        req_id = getattr(request.state, "request_id", get_request_id())
        if isinstance(exc.detail, dict):
            message = str(exc.detail.get("message") or "Error en la solicitud.")
            details = exc.detail
        else:
            message = exc.detail if isinstance(exc.detail, str) else "Error en la solicitud."
            details = None
        return _build_error_response(
            status_code=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            message=message,
            request_id=req_id,
            path=request.url.path,
            details=details,
            headers=exc.headers,
        )

    @application.exception_handler(ForensicsError)
    async def forensics_exception_handler(
        request: Request,
        exc: ForensicsError,
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", get_request_id())
        return _build_error_response(
            status_code=exc.http_status,
            code=exc.code,
            message=exc.message,
            request_id=req_id,
            path=request.url.path,
            details=exc.details or None,
        )

    @application.exception_handler(SettlementError)
    async def settlement_exception_handler(
        request: Request,
        exc: SettlementError,
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", get_request_id())
        return _build_error_response(
            status_code=exc.http_status,
            code=exc.code,
            message=exc.message,
            request_id=req_id,
            path=request.url.path,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", get_request_id())
        sanitized_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", "Valor inválido."),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return _build_error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            message="Los datos enviados no cumplen con el esquema requerido.",
            request_id=req_id,
            path=request.url.path,
            details=sanitized_errors,
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = getattr(request.state, "request_id", get_request_id())
        logger.error(
            "Error interno no controlado (%s)",
            type(exc).__name__,
            extra={
                "event": "unhandled_exception",
                "method": request.method,
                "path": request.url.path,
                "error_code": "INTERNAL_SERVER_ERROR",
                "request_id": req_id,
            },
        )
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_SERVER_ERROR",
            message="Ocurrió un error interno inesperado. Consulte con soporte usando request_id.",
            request_id=req_id,
            path=request.url.path,
        )

    application.include_router(api_v1_router, prefix="/v1")
    return application


app = create_app()
