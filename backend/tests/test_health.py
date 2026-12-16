"""Pruebas iniciales del esqueleto FastAPI, healthcheck, logging JSON y seguridad OWASP."""

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1 import health as health_module
from app.core.config import Settings
from app.core.logging import JsonFormatter, request_id_ctx
from app.main import create_app


async def test_health_ok_with_mocked_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /v1/health retorna HTTP 200, flags reales y headers de seguridad OWASP."""

    async def fake_pg(*_args: object, **_kwargs: object) -> tuple[bool, bool, bool]:
        return True, False, True

    async def fake_redis(*_args: object, **_kwargs: object) -> bool:
        return True

    monkeypatch.setattr(health_module, "check_postgres_pgvector", fake_pg)
    monkeypatch.setattr(health_module, "check_redis", fake_redis)

    app = create_app(Settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/v1/health", headers={"X-Request-ID": "req-health-200"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["postgres"] is True
    assert body["postgres_pgvector"] is True
    assert body["pgvector_extension_available"] is True
    assert body["redis"] is True

    assert response.headers["X-Request-ID"] == "req-health-200"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]


async def test_health_degraded_when_redis_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /v1/health retorna HTTP 503 cuando Redis falla."""

    async def fake_pg(*_args: object, **_kwargs: object) -> tuple[bool, bool, bool]:
        return True, True, True

    async def fake_redis(*_args: object, **_kwargs: object) -> bool:
        return False

    monkeypatch.setattr(health_module, "check_postgres_pgvector", fake_pg)
    monkeypatch.setattr(health_module, "check_redis", fake_redis)

    app = create_app(Settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/v1/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["postgres"] is True
    assert body["postgres_pgvector"] is True
    assert body["redis"] is False


async def test_swagger_docs_and_openapi_available() -> None:
    """Swagger /docs y esquema /openapi.json responden 200 y exponen /v1/health."""
    app = create_app(Settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        docs_res = await client.get("/docs")
        openapi_res = await client.get("/openapi.json")

    assert docs_res.status_code == 200
    assert "cdn.jsdelivr.net" in docs_res.headers["Content-Security-Policy"]
    assert openapi_res.status_code == 200
    assert "/v1/health" in openapi_res.json()["paths"]


async def test_global_error_handler_hides_stack_trace() -> None:
    """El manejador global de errores oculta stack traces y retorna request_id."""
    app = create_app(Settings())

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("sensitive_sql_password")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/_boom", headers={"X-Request-ID": "req-boom-500"})

    assert response.status_code == 500
    raw_text = response.text
    assert "Traceback" not in raw_text
    assert "sensitive_sql_password" not in raw_text
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert body["error"]["request_id"] == "req-boom-500"
    assert response.headers["X-Request-ID"] == "req-boom-500"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_json_logging_includes_request_id_latency_and_masks_pii() -> None:
    """JsonFormatter serializa request_id, latency_ms y enmascara PII (Ley 25.326)."""
    formatter = JsonFormatter()
    token = request_id_ctx.set("req-log-123")
    try:
        record = logging.LogRecord(
            name="visio.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Usuario perito@visioperitaje.ar CUIT 20-34567890-1 DNI 34567890 procesado",
            args=(),
            exc_info=None,
        )
        record.latency_ms = 14.25
        record.method = "GET"
        record.path = "/v1/health"
        record.status_code = 200

        parsed = json.loads(formatter.format(record))
    finally:
        request_id_ctx.reset(token)

    assert parsed["request_id"] == "req-log-123"
    assert parsed["latency_ms"] == 14.25
    assert parsed["method"] == "GET"
    assert parsed["status_code"] == 200
    assert "perito@visioperitaje.ar" not in parsed["message"]
    assert "20-34567890-1" not in parsed["message"]
    assert "34567890" not in parsed["message"]
    assert "[REDACTED_EMAIL]" in parsed["message"]
    assert "[REDACTED_CUIT]" in parsed["message"]
    assert "[REDACTED_DNI]" in parsed["message"]


def test_settings_rejects_weak_jwt_secret_in_production() -> None:
    """Settings rechaza placeholders o claves cortas cuando APP_ENV=production."""
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            jwt_secret_key="CHANGE_ME_GENERATE_WITH_OPENSSL_RAND_HEX_32",
        )

    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            jwt_secret_key="a" * 40,
            cors_origins="*",
        )

    valid = Settings(
        app_env="production",
        jwt_secret_key="a" * 40,
    )
    assert valid.app_env == "production"
    assert valid.cors_origins_list == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_async_database_url_normalizes_cloud_ssl_and_pgbouncer_params() -> None:
    """async_database_url_and_connect_args limpia sslmode/channel_binding y detecta PgBouncer."""
    neon_settings = Settings(
        database_url=(
            "postgresql://user:pass@ep-cool-pooler.us-east-1.aws.neon.tech/neondb"
            "?sslmode=require&channel_binding=require"
        )
    )
    neon_url, neon_args = neon_settings.async_database_url_and_connect_args()
    assert neon_url == (
        "postgresql+asyncpg://user:pass@ep-cool-pooler.us-east-1.aws.neon.tech/neondb"
    )
    assert neon_args == {"ssl": "require", "statement_cache_size": 0}

    supa_settings = Settings(
        database_url=(
            "postgres://postgres.abc:secret@aws-0-sa-east-1.pooler.supabase.com:6543/postgres"
            "?sslmode=require"
        )
    )
    supa_url, supa_args = supa_settings.async_database_url_and_connect_args()
    assert supa_url == (
        "postgresql+asyncpg://postgres.abc:secret@aws-0-sa-east-1.pooler.supabase.com:6543/postgres"
    )
    assert supa_args == {"ssl": "require", "statement_cache_size": 0}


def test_health_live_integration() -> None:
    """Prueba de integración real contra PostgreSQL+pgvector y Redis de Docker Compose."""
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["postgres"] is True
    assert body["postgres_pgvector"] is True
    assert body["redis"] is True
