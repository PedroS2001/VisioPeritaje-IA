"""Fixtures compartidas de pytest para aislar el estado de rate limiting en Redis."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from redis import Redis

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _isolate_rate_limit_namespace(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Asigna un prefijo Redis único por test evitando contaminación entre pruebas."""
    monkeypatch.setenv("RATE_LIMIT_KEY_PREFIX", f"pytest_rl_{uuid4().hex[:10]}")
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def _cleanup_pytest_rate_limit_keys() -> Iterator[None]:
    """Limpia en Redis todas las claves temporales pytest_rl_* al cerrar la sesión."""
    yield
    try:
        settings = get_settings()
        client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        try:
            keys = list(client.scan_iter(match="pytest_rl_*"))
            if keys:
                client.delete(*keys)
        finally:
            client.close()
    except Exception:
        pass
