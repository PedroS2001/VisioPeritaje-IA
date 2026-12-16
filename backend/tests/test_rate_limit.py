"""Pruebas de Rate Limiting Redis (OWASP API4), Headers HTTP OWASP y Privacidad PII."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
from pydantic import BaseModel, field_validator
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.logging import JsonFormatter, mask_pii, mask_pii_value, request_id_ctx
from app.core.rate_limit import (
    RedisRateLimiter,
    extract_client_ip,
    hash_identifier,
)
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import (
    FranquiciaTipo,
    Poliza,
    PolizaEstado,
    Siniestro,
    SiniestroEstado,
    Tenant,
    User,
    UserRole,
    Vehiculo,
    VlmModelTier,
)
from app.services.vlm import (
    MockVLMProvider,
    VLMAnalysisRequest,
    VLMProviderInterface,
    VLMProviderResult,
    create_vlm_orchestrator,
)


async def _cleanup_redis_prefix(redis_client: Redis | None, prefix: str) -> None:
    """Elimina únicamente las claves de rate limit creadas durante el test."""
    if redis_client is None:
        return
    try:
        keys = [key async for key in redis_client.scan_iter(match=f"{prefix}:*")]
        if keys:
            await redis_client.delete(*keys)
    except Exception:
        pass


async def _cleanup_tenant(session_factory: object, tenant_id: object) -> None:
    """Limpia en orden seguro todas las filas del tenant efímero creado en pruebas."""
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
        for table in (
            "audit_logs",
            "liquidaciones_oficiales",
            "detecciones_pieza_ia",
            "dictamenes_periciales_ia",
            "items_presupuesto_taller",
            "presupuestos_taller",
            "fotos_siniestro",
            "siniestros",
            "fotos_inspeccion_previa",
            "vehiculos",
            "polizas",
            "users",
        ):
            await session.execute(
                text(f"DELETE FROM {table} WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        await session.execute(
            text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id}
        )


class _PiiEchoBody(BaseModel):
    """Modelo de prueba que refleja PII en el ValueError para validar máscara en 422."""

    texto: str

    @field_validator("texto")
    @classmethod
    def _reject_with_pii(cls, value: str) -> str:
        raise ValueError(f"valor rechazado para {value}")


class _SpyVLMProvider(VLMProviderInterface):
    """Proveedor VLM espía para comprobar que HTTP 429 bloquea antes de invocar al modelo."""

    def __init__(self, settings: Settings) -> None:
        self._mock = MockVLMProvider(settings=settings)
        self.calls = 0

    @property
    def backend_name(self) -> str:
        return "mock"

    def estimate_cost_usd(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        tier: str | VlmModelTier = "TIER_1",
    ) -> Decimal:
        return self._mock.estimate_cost_usd(prompt_tokens, completion_tokens, tier=tier)

    async def analyze_damage(self, request: VLMAnalysisRequest) -> VLMProviderResult:
        self.calls += 1
        return await self._mock.analyze_damage(request)


async def test_global_ip_rate_limit_triggers_429_and_preserves_health_and_options() -> None:
    """Superar cuota global por IP retorna HTTP 429 sin bloquear /v1/health ni OPTIONS."""
    prefix = f"test_rl_ip_{uuid4().hex[:8]}"
    base = get_settings()
    cfg = base.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_key_prefix": prefix,
            "rate_limit_ip_per_minute": 3,
        }
    )
    app = create_app(cfg)

    async with app.router.lifespan_context(app):
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                for expected_remaining in ("2", "1", "0"):
                    res = await client.get(
                        "/v1/claims",
                        headers={"X-Request-ID": f"req-ip-{expected_remaining}"},
                    )
                    # Sin token retorna 401, pero cuenta y propaga X-RateLimit-*
                    assert res.status_code == 401
                    assert res.headers["X-RateLimit-Limit"] == "3"
                    assert res.headers["X-RateLimit-Remaining"] == expected_remaining
                    assert int(res.headers["X-RateLimit-Reset"]) >= 1

                blocked = await client.get("/v1/claims", headers={"X-Request-ID": "req-ip-blocked"})
                assert blocked.status_code == 429
                body = blocked.json()
                assert body["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                assert body["error"]["request_id"] == "req-ip-blocked"
                assert int(blocked.headers["Retry-After"]) >= 1
                assert blocked.headers["X-RateLimit-Limit"] == "3"
                assert blocked.headers["X-RateLimit-Remaining"] == "0"
                assert blocked.headers["X-Content-Type-Options"] == "nosniff"
                assert blocked.headers["X-Frame-Options"] == "DENY"
                assert blocked.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
                assert "default-src 'none'" in blocked.headers["Content-Security-Policy"]
                assert (
                    blocked.headers["Permissions-Policy"]
                    == "camera=(), microphone=(), geolocation=()"
                )
                assert blocked.headers["Cache-Control"] == "no-store"

                # /v1/health y preflight OPTIONS siguen exentos del bloqueo por IP
                health_res = await client.get("/v1/health")
                assert health_res.status_code == 200
                options_res = await client.options(
                    "/v1/claims",
                    headers={
                        "Origin": "http://localhost:5173",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert options_res.status_code == 200
        finally:
            await _cleanup_redis_prefix(app.state.redis_client, prefix)


async def test_user_rate_limit_on_create_claim_isolates_users() -> None:
    """La cuota horaria de POST /v1/claims aplica por usuario y no bloquea a otro usuario."""
    prefix = f"test_rl_claims_{uuid4().hex[:8]}"
    base = get_settings()
    cfg = base.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_key_prefix": prefix,
            "rate_limit_ip_per_minute": 100,
            "rate_limit_claims_per_hour": 2,
        }
    )
    engine = create_db_engine(cfg)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    user_a_id = uuid4()
    user_b_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    patente = f"RL{suffix[:3].upper()}AA"
    pw_hash = hash_password("RateLimit#2026")
    now = datetime.now(UTC)

    app = create_app(cfg)
    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"rl-claims-{suffix}",
                        nombre="Aseguradora RateLimit SA",
                        activo=True,
                    ),
                    User(
                        id=user_a_id,
                        tenant_id=tenant_id,
                        email=f"taller-a-{suffix}@visioperitaje.ar",
                        password_hash=pw_hash,
                        nombre_completo="Taller A",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-A",
                        activo=True,
                    ),
                    User(
                        id=user_b_id,
                        tenant_id=tenant_id,
                        email=f"taller-b-{suffix}@visioperitaje.ar",
                        password_hash=pw_hash,
                        nombre_completo="Taller B",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-B",
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-RL-{suffix}",
                        asegurado_nombre="Titular RL",
                        cobertura_tipo="TODO_RIESGO",
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        suma_asegurada=Decimal("20000000.00"),
                        estado=PolizaEstado.VIGENTE,
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        patente=patente,
                        vin=f"8ADRL{suffix[:12].upper()}",
                        marca="Peugeot",
                        modelo="208",
                        version="Feline",
                        anio=2023,
                        color="Gris",
                    ),
                ]
            )

        token_a, _ = create_access_token(
            user_id=user_a_id,
            tenant_id=tenant_id,
            rol=UserRole.TALLER,
            email=f"taller-a-{suffix}@visioperitaje.ar",
            taller_codigo="TAL-A",
            settings=cfg,
        )
        token_b, _ = create_access_token(
            user_id=user_b_id,
            tenant_id=tenant_id,
            rol=UserRole.TALLER,
            email=f"taller-b-{suffix}@visioperitaje.ar",
            taller_codigo="TAL-B",
            settings=cfg,
        )

        payload_base = {
            "vehiculo_id": str(vehiculo_id),
            "fecha_ocurrencia": (now - timedelta(days=1)).isoformat(),
            "relato_denuncia": "Choque menor en estacionamiento.",
        }

        async with app.router.lifespan_context(app):
            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    r1 = await client.post(
                        "/v1/claims",
                        json={**payload_base, "numero_siniestro": f"#RL-{suffix}-1"},
                        headers={"Authorization": f"Bearer {token_a}"},
                    )
                    assert r1.status_code == 201
                    assert r1.headers["X-RateLimit-Remaining"] == "1"

                    r2 = await client.post(
                        "/v1/claims",
                        json={**payload_base, "numero_siniestro": f"#RL-{suffix}-2"},
                        headers={"Authorization": f"Bearer {token_a}"},
                    )
                    assert r2.status_code == 201
                    assert r2.headers["X-RateLimit-Remaining"] == "0"

                    r3_blocked = await client.post(
                        "/v1/claims",
                        json={**payload_base, "numero_siniestro": f"#RL-{suffix}-3"},
                        headers={"Authorization": f"Bearer {token_a}"},
                    )
                    assert r3_blocked.status_code == 429
                    assert r3_blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                    assert int(r3_blocked.headers["Retry-After"]) >= 1

                    # Usuario B conserva su propia cuota independiente
                    rb = await client.post(
                        "/v1/claims",
                        json={**payload_base, "numero_siniestro": f"#RL-{suffix}-B1"},
                        headers={"Authorization": f"Bearer {token_b}"},
                    )
                    assert rb.status_code == 201
                    assert rb.headers["X-RateLimit-Remaining"] == "1"
            finally:
                await _cleanup_redis_prefix(app.state.redis_client, prefix)
    finally:
        await _cleanup_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_analyze_damage_rate_limit_blocks_before_invoking_vlm(tmp_path: Path) -> None:
    """Al superar rate_limit_analyze_per_minute retorna 429 sin consumir llamadas VLM."""
    prefix = f"test_rl_vlm_{uuid4().hex[:8]}"
    base = get_settings()
    cfg = base.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_key_prefix": prefix,
            "rate_limit_ip_per_minute": 100,
            "rate_limit_analyze_per_minute": 2,
            "storage_backend": "local",
            "local_storage_path": str(tmp_path / "storage_rl"),
            "llm_backend": "mock",
        }
    )
    engine = create_db_engine(cfg)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()
    suffix = tenant_id.hex[:8]
    perito_id = uuid4()
    poliza_id = uuid4()
    vehiculo_id = uuid4()
    siniestro_id = uuid4()
    pw_hash = hash_password("RateLimitVlm#2026")
    now = datetime.now(UTC)

    spy_provider = _SpyVLMProvider(cfg)
    app = create_app(cfg)
    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_id,
                        slug=f"rl-vlm-{suffix}",
                        nombre="Aseguradora RL VLM SA",
                        activo=True,
                    ),
                    User(
                        id=perito_id,
                        tenant_id=tenant_id,
                        email=f"perito-rl-{suffix}@visioperitaje.ar",
                        password_hash=pw_hash,
                        nombre_completo="Perito RL",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_id,
                        tenant_id=tenant_id,
                        numero_poliza=f"POL-VLM-{suffix}",
                        asegurado_nombre="Titular VLM",
                        cobertura_tipo="TODO_RIESGO",
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("100000.00"),
                        suma_asegurada=Decimal("20000000.00"),
                        estado=PolizaEstado.VIGENTE,
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Vehiculo(
                        id=vehiculo_id,
                        tenant_id=tenant_id,
                        poliza_id=poliza_id,
                        patente=f"VM{suffix[:3].upper()}BB",
                        vin=f"8ADVM{suffix[:12].upper()}",
                        marca="Toyota",
                        modelo="Hilux",
                        version="SRX",
                        anio=2024,
                        color="Blanco",
                    ),
                    Siniestro(
                        id=siniestro_id,
                        tenant_id=tenant_id,
                        vehiculo_id=vehiculo_id,
                        creado_por_user_id=perito_id,
                        numero_siniestro=f"#RLVLM-{suffix}",
                        fecha_ocurrencia=now - timedelta(days=2),
                        fecha_denuncia=now - timedelta(days=1),
                        sla_vencimiento_art56=now + timedelta(days=29),
                        relato_denuncia="Golpe lateral sin fotos cargadas aún.",
                        estado=SiniestroEstado.EVIDENCIA_CARGADA,
                    ),
                ]
            )

        token, _ = create_access_token(
            user_id=perito_id,
            tenant_id=tenant_id,
            rol=UserRole.PERITO_AUDITOR,
            email=f"perito-rl-{suffix}@visioperitaje.ar",
            settings=cfg,
        )

        async with app.router.lifespan_context(app):
            app.state.vlm_orchestrator = create_vlm_orchestrator(
                settings=cfg,
                primary_provider=spy_provider,
                embedding_provider=app.state.embedding_provider,
                redis_client=app.state.redis_client,
            )
            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    for _ in range(2):
                        res = await client.post(
                            f"/v1/claims/{siniestro_id}/analyze-damage",
                            headers={"Authorization": f"Bearer {token}"},
                        )
                        # Sin fotos válidas falla en barrera USD 0 (422), pero consume cuota
                        assert res.status_code == 422

                    blocked = await client.post(
                        f"/v1/claims/{siniestro_id}/analyze-damage",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    assert blocked.status_code == 429
                    assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                    assert int(blocked.headers["Retry-After"]) >= 1
                    assert spy_provider.calls == 0
            finally:
                await _cleanup_redis_prefix(app.state.redis_client, prefix)
    finally:
        await _cleanup_tenant(session_factory, tenant_id)
        await engine.dispose()


async def test_login_bruteforce_protection_blocks_after_failures_without_storing_email() -> None:
    """Tras N fallos de login retorna 429 y no almacena el email en texto plano en claves Redis."""
    prefix = f"test_rl_auth_{uuid4().hex[:8]}"
    base = get_settings()
    cfg = base.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_key_prefix": prefix,
            "rate_limit_ip_per_minute": 100,
            "rate_limit_login_per_minute": 100,
            "rate_limit_login_failures_per_minute": 3,
        }
    )
    app = create_app(cfg)
    target_email = f"victima-{uuid4().hex[:8]}@visioperitaje.ar"

    async with app.router.lifespan_context(app):
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                for _ in range(3):
                    res = await client.post(
                        "/v1/auth/login",
                        json={"email": target_email, "password": "ClaveIncorrecta#1"},
                    )
                    assert res.status_code == 401

                blocked = await client.post(
                    "/v1/auth/login",
                    json={"email": target_email, "password": "ClaveIncorrecta#2"},
                )
                assert blocked.status_code == 429
                assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                assert int(blocked.headers["Retry-After"]) >= 1

                # Verifica que ninguna clave Redis contenga el correo en texto plano
                redis_keys = [
                    key async for key in app.state.redis_client.scan_iter(match=f"{prefix}:*")
                ]
                assert redis_keys
                expected_digest = hash_identifier(target_email)
                assert any(expected_digest in key for key in redis_keys)
                assert all(target_email not in key for key in redis_keys)
        finally:
            await _cleanup_redis_prefix(app.state.redis_client, prefix)


async def test_memory_fallback_when_redis_unavailable_still_enforces_429() -> None:
    """Si Redis falla con RedisError o es None, el fallback en memoria aplica 429 sin 500."""
    prefix = f"test_rl_mem_{uuid4().hex[:8]}"
    base = get_settings()
    cfg = base.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_key_prefix": prefix,
            "rate_limit_ip_per_minute": 2,
        }
    )
    app = create_app(cfg)

    class _BrokenRedis:
        async def eval(self, *_args: object, **_kwargs: object) -> object:
            raise RedisConnectionError("Redis offline simulado")

        async def get(self, *_args: object, **_kwargs: object) -> object:
            raise RedisConnectionError("Redis offline simulado")

        async def ttl(self, *_args: object, **_kwargs: object) -> object:
            raise RedisConnectionError("Redis offline simulado")

    app.state.rate_limiter = RedisRateLimiter(cfg, redis_client=_BrokenRedis())  # type: ignore[arg-type]

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.get("/v1/claims")
        r2 = await client.get("/v1/claims")
        r3 = await client.get("/v1/claims")

    assert r1.status_code == 401
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert r2.status_code == 401
    assert r2.headers["X-RateLimit-Remaining"] == "0"
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1

    # Fallback también con redis_client=None
    limiter_no_redis = RedisRateLimiter(cfg, redis_client=None)
    d1 = await limiter_no_redis.check(scope="s", identifier="u1", limit=1, window_seconds=60)
    d2 = await limiter_no_redis.check(scope="s", identifier="u1", limit=1, window_seconds=60)
    assert d1.allowed is True
    assert d1.backend == "memory"
    assert d2.allowed is False
    assert d2.backend == "memory"


def test_extract_client_ip_proxy_trust_flag() -> None:
    """Ignora X-Forwarded-For cuando trust_proxy_headers=False y lo sanitiza cuando es True."""
    fake_request = SimpleNamespace(
        headers={"X-Forwarded-For": "198.51.100.42, 10.0.0.1", "X-Real-IP": "198.51.100.99"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    untrusted_cfg = Settings(rate_limit_trust_proxy_headers=False)
    trusted_cfg = Settings(rate_limit_trust_proxy_headers=True)

    assert extract_client_ip(fake_request, untrusted_cfg) == "127.0.0.1"  # type: ignore[arg-type]
    assert extract_client_ip(fake_request, trusted_cfg) == "198.51.100.42"  # type: ignore[arg-type]

    spoofed_request = SimpleNamespace(
        headers={"X-Forwarded-For": "not-an-ip;redis:inject"},
        client=SimpleNamespace(host="10.20.30.40"),
    )
    assert extract_client_ip(spoofed_request, trusted_cfg) == "10.20.30.40"  # type: ignore[arg-type]


async def test_owasp_security_headers_and_hsts_in_production_or_https() -> None:
    """Valida headers OWASP completos y Strict-Transport-Security en producción o HTTPS."""
    prefix = f"test_rl_hdr_{uuid4().hex[:8]}"
    base = get_settings()
    prod_cfg = base.model_copy(
        update={
            "app_env": "production",
            "jwt_secret_key": "a" * 40,
            "rate_limit_enabled": False,
            "rate_limit_key_prefix": prefix,
        }
    )
    prod_app = create_app(prod_cfg)
    transport = httpx.ASGITransport(app=prod_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/openapi.json")

    assert res.status_code == 200
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert res.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
    assert "max-age=31536000" in res.headers["Strict-Transport-Security"]

    dev_cfg = base.model_copy(update={"app_env": "development", "rate_limit_enabled": False})
    dev_app = create_app(dev_cfg)
    dev_transport = httpx.ASGITransport(app=dev_app)
    async with httpx.AsyncClient(transport=dev_transport, base_url="http://test") as client:
        http_res = await client.get("/v1/claims")
        https_res = await client.get("/v1/claims", headers={"X-Forwarded-Proto": "https"})

    assert "Strict-Transport-Security" not in http_res.headers
    assert http_res.headers["Cache-Control"] == "no-store"
    assert http_res.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
    assert "max-age=31536000" in https_res.headers["Strict-Transport-Security"]


async def test_extended_pii_masking_in_logs_and_validation_errors() -> None:
    """Enmascara JWT, API keys, documento y patente de tercero preservando patente propia."""
    raw = (
        "Peugeot 208 patente AF-324-KP del 2026-12-08 por $1.420.000. "
        "El tercero patente AB-123-CD con documento N° 30.123.456. "
        "Auth Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.sig1234567890 "
        "key AIzaSyDummyTestKey1234567890123456789012"
    )
    masked = mask_pii(raw)

    assert "AF-324-KP" in masked
    assert "$1.420.000" in masked
    assert "2026-12-08" in masked
    assert "AB-123-CD" not in masked
    assert "30.123.456" not in masked
    assert "eyJhbGciOiJIUzI1NiJ9" not in masked
    assert "AIzaSyDummyTestKey" not in masked
    assert "[REDACTED_PLATE]" in masked
    assert "[REDACTED_DNI]" in masked
    assert "Bearer [REDACTED_TOKEN]" in masked
    assert "[REDACTED_API_KEY]" in masked

    nested = mask_pii_value({"email": "persona@ejemplo.ar", "items": ["DNI 32111222"]})
    assert nested == {"email": "[REDACTED_EMAIL]", "items": ["[REDACTED_DNI]"]}

    # JsonFormatter también enmascara campos estructurados extra
    formatter = JsonFormatter()
    token = request_id_ctx.set("req-pii-json")
    try:
        record = logging.LogRecord(
            name="visio.test.pii",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Evento auditado",
            args=(),
            exc_info=None,
        )
        record.error_code = "ERR: contacto@dominio.ar"
        parsed = json.loads(formatter.format(record))
    finally:
        request_id_ctx.reset(token)
    assert parsed["error_code"] == "ERR: [REDACTED_EMAIL]"

    # RequestValidationError enmascara PII si un validador la refleja en el mensaje
    dev_app = create_app(get_settings().model_copy(update={"rate_limit_enabled": False}))

    @dev_app.post("/_test-validation-pii")
    async def _sample_route(body: _PiiEchoBody) -> dict[str, str]:
        return {"texto": body.texto}

    transport = httpx.ASGITransport(app=dev_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res_422 = await client.post(
            "/_test-validation-pii",
            json={"texto": "cliente@empresa.ar DNI 30123456"},
        )

    assert res_422.status_code == 422
    body_422 = res_422.json()
    assert body_422["error"]["code"] == "VALIDATION_ERROR"
    msg_422 = body_422["error"]["details"][0]["msg"]
    assert "cliente@empresa.ar" not in msg_422
    assert "30123456" not in msg_422
    assert "[REDACTED_EMAIL]" in msg_422
    assert "[REDACTED_DNI]" in msg_422
