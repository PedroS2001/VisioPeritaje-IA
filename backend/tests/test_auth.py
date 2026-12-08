"""Pruebas unitarias y de integración para autenticación JWT, RBAC y RLS multi-tenant."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from fastapi import Depends
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.core.security import (
    AuthTokenError,
    create_access_token,
    decode_access_token,
    get_current_user,
    get_tenant_db_session,
    hash_password,
    needs_rehash,
    require_roles,
    verify_password,
)
from app.main import create_app
from app.models import FranquiciaTipo, Poliza, PolizaEstado, Tenant, User, UserRole


def _test_settings() -> Settings:
    """Devuelve Settings determinístico para pruebas unitarias de JWT."""
    return Settings(
        app_env="test",
        jwt_secret_key="test-jwt-secret-visio-peritaje-ia-2026-abcdef",
        jwt_algorithm="HS256",
        jwt_access_token_expire_minutes=30,
    )


def test_argon2_password_hashing_and_verification() -> None:
    """Argon2id verifica contraseñas válidas, rechaza inválidas y resiste hashes corruptos."""
    plain = "PeritoSeguro2026!"
    hashed = hash_password(plain)

    assert hashed.startswith("$argon2id$")
    assert verify_password(plain, hashed) is True
    assert verify_password("OtraClave2026!", hashed) is False
    assert verify_password("", hashed) is False
    assert verify_password(plain, "texto-no-hasheado") is False
    assert needs_rehash(hashed) is False
    assert needs_rehash("texto-no-hasheado") is True

    with pytest.raises(ValueError):
        hash_password("")


def test_jwt_roundtrip_and_security_rejections() -> None:
    """Valida emisión/decodificación JWT y rechazo de expirados, alterados o alg=none."""
    settings = _test_settings()
    user_id = uuid4()
    tenant_id = uuid4()

    token, expires_in = create_access_token(
        user_id=user_id,
        tenant_id=tenant_id,
        rol=UserRole.PERITO_AUDITOR,
        email="perito@visioperitaje.ar",
        taller_codigo=None,
        settings=settings,
    )
    assert expires_in == 1800

    decoded = decode_access_token(token, settings=settings)
    assert decoded.user_id == user_id
    assert decoded.tenant_id == tenant_id
    assert decoded.rol == UserRole.PERITO_AUDITOR
    assert decoded.email == "perito@visioperitaje.ar"
    assert decoded.taller_codigo is None

    # Token expirado
    expired_token, _ = create_access_token(
        user_id=user_id,
        tenant_id=tenant_id,
        rol=UserRole.TALLER,
        email="taller@visioperitaje.ar",
        settings=settings,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(AuthTokenError):
        decode_access_token(expired_token, settings=settings)

    # Firma alterada
    other_settings = Settings(
        app_env="test",
        jwt_secret_key="otro-secreto-completamente-distinto-123456",
    )
    with pytest.raises(AuthTokenError):
        decode_access_token(token, settings=other_settings)

    # Algoritmo alg=none rechazado
    header_b64 = base64.urlsafe_b64encode(
        json.dumps({"alg": "none", "typ": "JWT"}).encode()
    ).decode().rstrip("=")
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(
            {
                "sub": str(user_id),
                "tenant_id": str(tenant_id),
                "rol": UserRole.GERENTE_ANTIFRAUDE.value,
                "type": "access",
                "iat": int(datetime.now(UTC).timestamp()),
                "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
            }
        ).encode()
    ).decode().rstrip("=")
    alg_none_token = f"{header_b64}.{payload_b64}."
    with pytest.raises(AuthTokenError):
        decode_access_token(alg_none_token, settings=settings)

    # Claims obligatorios faltantes o tipo erróneo
    missing_claim_token = jwt.encode(
        {
            "sub": str(user_id),
            "rol": UserRole.TALLER.value,
            "type": "access",
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(AuthTokenError):
        decode_access_token(missing_claim_token, settings=settings)

    wrong_type_token = jwt.encode(
        {
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "rol": UserRole.TALLER.value,
            "type": "refresh",
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(AuthTokenError):
        decode_access_token(wrong_type_token, settings=settings)


async def test_auth_login_me_and_rbac_integration() -> None:
    """Prueba /v1/auth/login, /v1/auth/me, revocación en DB y control RBAC por rol."""
    engine = create_db_engine()
    session_factory = create_session_factory(engine)

    tenant_active_id = uuid4()
    tenant_inactive_id = uuid4()
    perito_id = uuid4()
    taller_id = uuid4()
    gerente_id = uuid4()
    inactive_user_id = uuid4()
    inactive_tenant_user_id = uuid4()

    suffix = tenant_active_id.hex[:8]
    perito_email = f"perito-{suffix}@visioperitaje.ar"
    taller_email = f"taller-{suffix}@visioperitaje.ar"
    gerente_email = f"gerente-{suffix}@visioperitaje.ar"
    inactive_user_email = f"inactivo-{suffix}@visioperitaje.ar"
    inactive_tenant_email = f"tenant-off-{suffix}@visioperitaje.ar"
    password = "ClaveSegura#2026"
    pw_hash = hash_password(password)

    app = create_app()

    @app.get("/_rbac/taller-only")
    async def taller_only(
        user: User = Depends(require_roles(UserRole.TALLER)),
    ) -> dict[str, str]:
        return {"ok": user.rol}

    @app.get("/_rbac/perito-only")
    async def perito_only(
        user: User = Depends(require_roles(UserRole.PERITO_AUDITOR)),
    ) -> dict[str, str]:
        return {"ok": user.rol}

    @app.get("/_rbac/auditoria-o-fraude")
    async def audit_or_fraud(
        user: User = Depends(
            require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
        ),
    ) -> dict[str, str]:
        return {"ok": user.rol}

    try:
        async with session_factory() as setup_session, setup_session.begin():
            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_active_id,
                        slug=f"aseg-activa-{suffix}",
                        nombre="Aseguradora Activa SA",
                        activo=True,
                    ),
                    Tenant(
                        id=tenant_inactive_id,
                        slug=f"aseg-inactiva-{suffix}",
                        nombre="Aseguradora Suspendida SA",
                        activo=False,
                    ),
                    User(
                        id=perito_id,
                        tenant_id=tenant_active_id,
                        email=perito_email,
                        password_hash=pw_hash,
                        nombre_completo="Ana Perito",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    User(
                        id=taller_id,
                        tenant_id=tenant_active_id,
                        email=taller_email,
                        password_hash=pw_hash,
                        nombre_completo="Taller Homologado Sur",
                        rol=UserRole.TALLER,
                        taller_codigo="TAL-SUR-01",
                        activo=True,
                    ),
                    User(
                        id=gerente_id,
                        tenant_id=tenant_active_id,
                        email=gerente_email,
                        password_hash=pw_hash,
                        nombre_completo="Carlos Antifraude",
                        rol=UserRole.GERENTE_ANTIFRAUDE,
                        activo=True,
                    ),
                    User(
                        id=inactive_user_id,
                        tenant_id=tenant_active_id,
                        email=inactive_user_email,
                        password_hash=pw_hash,
                        nombre_completo="Usuario Inactivo",
                        rol=UserRole.TALLER,
                        activo=False,
                    ),
                    User(
                        id=inactive_tenant_user_id,
                        tenant_id=tenant_inactive_id,
                        email=inactive_tenant_email,
                        password_hash=pw_hash,
                        nombre_completo="Usuario Tenant Inactivo",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Login exitoso normalizando email con espacios y mayúsculas
                res_perito = await client.post(
                    "/v1/auth/login",
                    json={"email": f"  {perito_email.upper()}  ", "password": password},
                )
                assert res_perito.status_code == 200
                body_perito = res_perito.json()
                assert body_perito["token_type"] == "bearer"
                assert body_perito["expires_in"] > 0
                assert body_perito["user"]["email"] == perito_email
                assert body_perito["user"]["rol"] == UserRole.PERITO_AUDITOR.value
                assert body_perito["user"]["tenant_id"] == str(tenant_active_id)
                assert body_perito["user"]["tenant_slug"] == f"aseg-activa-{suffix}"
                assert body_perito["user"]["tenant_nombre"] == "Aseguradora Activa SA"
                perito_token = body_perito["access_token"]

                res_taller = await client.post(
                    "/v1/auth/login",
                    json={"email": taller_email, "password": password},
                )
                assert res_taller.status_code == 200
                taller_token = res_taller.json()["access_token"]
                assert res_taller.json()["user"]["taller_codigo"] == "TAL-SUR-01"

                res_gerente = await client.post(
                    "/v1/auth/login",
                    json={"email": gerente_email, "password": password},
                )
                assert res_gerente.status_code == 200
                gerente_token = res_gerente.json()["access_token"]

                # 2. Credenciales inválidas, usuario inexistente, usuario inactivo, tenant inactivo
                bad_pw = await client.post(
                    "/v1/auth/login",
                    json={"email": perito_email, "password": "Incorrecta"},
                )
                assert bad_pw.status_code == 401
                assert bad_pw.headers.get("WWW-Authenticate") == "Bearer"
                assert bad_pw.json()["error"]["code"] == "HTTP_401"
                assert bad_pw.json()["error"]["message"] == "Credenciales inválidas."
                assert "Traceback" not in bad_pw.text

                missing_user = await client.post(
                    "/v1/auth/login",
                    json={"email": f"noexiste-{suffix}@visioperitaje.ar", "password": password},
                )
                assert missing_user.status_code == 401
                assert missing_user.headers.get("WWW-Authenticate") == "Bearer"
                assert missing_user.json()["error"]["message"] == "Credenciales inválidas."

                inactive_user_res = await client.post(
                    "/v1/auth/login",
                    json={"email": inactive_user_email, "password": password},
                )
                assert inactive_user_res.status_code == 401

                inactive_tenant_res = await client.post(
                    "/v1/auth/login",
                    json={"email": inactive_tenant_email, "password": password},
                )
                assert inactive_tenant_res.status_code == 401

                # 3. GET /v1/auth/me válido e inválido
                me_res = await client.get(
                    "/v1/auth/me",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert me_res.status_code == 200
                assert me_res.json()["id"] == str(perito_id)
                assert me_res.json()["rol"] == UserRole.PERITO_AUDITOR.value

                for bad_headers in (
                    {},
                    {"Authorization": "Basic dXNlcjpwYXNz"},
                    {"Authorization": "Bearer token-adulterado"},
                ):
                    unauth = await client.get("/v1/auth/me", headers=bad_headers)
                    assert unauth.status_code == 401
                    assert unauth.headers.get("WWW-Authenticate") == "Bearer"

                expired_jwt, _ = create_access_token(
                    user_id=perito_id,
                    tenant_id=tenant_active_id,
                    rol=UserRole.PERITO_AUDITOR,
                    email=perito_email,
                    settings=app.state.settings,
                    expires_delta=timedelta(seconds=-5),
                )
                exp_res = await client.get(
                    "/v1/auth/me",
                    headers={"Authorization": f"Bearer {expired_jwt}"},
                )
                assert exp_res.status_code == 401
                assert exp_res.headers.get("WWW-Authenticate") == "Bearer"

                # 4. RBAC por rol
                assert (await client.get("/_rbac/taller-only")).status_code == 401
                assert (
                    await client.get(
                        "/_rbac/taller-only",
                        headers={"Authorization": f"Bearer {taller_token}"},
                    )
                ).status_code == 200
                assert (
                    await client.get(
                        "/_rbac/taller-only",
                        headers={"Authorization": f"Bearer {perito_token}"},
                    )
                ).status_code == 403
                assert (
                    await client.get(
                        "/_rbac/perito-only",
                        headers={"Authorization": f"Bearer {taller_token}"},
                    )
                ).status_code == 403
                assert (
                    await client.get(
                        "/_rbac/auditoria-o-fraude",
                        headers={"Authorization": f"Bearer {gerente_token}"},
                    )
                ).status_code == 200
                assert (
                    await client.get(
                        "/_rbac/auditoria-o-fraude",
                        headers={"Authorization": f"Bearer {taller_token}"},
                    )
                ).status_code == 403

                # 5. Cambio de rol o desactivación en DB invalida token emitido previamente
                async with session_factory() as mutate_session, mutate_session.begin():
                    await mutate_session.execute(
                        text("UPDATE users SET rol = :rol WHERE id = :uid"),
                        {"rol": UserRole.TALLER.value, "uid": gerente_id},
                    )
                role_changed_res = await client.get(
                    "/v1/auth/me",
                    headers={"Authorization": f"Bearer {gerente_token}"},
                )
                assert role_changed_res.status_code == 401

                async with session_factory() as mutate_session, mutate_session.begin():
                    await mutate_session.execute(
                        text("UPDATE users SET activo = false WHERE id = :uid"),
                        {"uid": perito_id},
                    )
                deactivated_res = await client.get(
                    "/v1/auth/me",
                    headers={"Authorization": f"Bearer {perito_token}"},
                )
                assert deactivated_res.status_code == 401
    finally:
        async with session_factory() as cleanup_session, cleanup_session.begin():
            await cleanup_session.execute(
                text(
                    "DELETE FROM users WHERE id IN (:u1, :u2, :u3, :u4, :u5)"
                ),
                {
                    "u1": perito_id,
                    "u2": taller_id,
                    "u3": gerente_id,
                    "u4": inactive_user_id,
                    "u5": inactive_tenant_user_id,
                },
            )
            await cleanup_session.execute(
                text("DELETE FROM tenants WHERE id IN (:t1, :t2)"),
                {"t1": tenant_active_id, "t2": tenant_inactive_id},
            )
        await engine.dispose()


async def test_jwt_injects_rls_tenant_context_under_non_superuser_role() -> None:
    """Valida /v1/auth/login y get_tenant_db_session bajo rol NOSUPERUSER NOBYPASSRLS."""
    base_settings = get_settings()
    admin_engine = create_db_engine(base_settings)
    admin_session_factory = create_session_factory(admin_engine)

    role_name = "visio_auth_rls_test_role"
    role_password = "visio_auth_rls_test_pw_2026"

    tenant_a_id = uuid4()
    tenant_b_id = uuid4()
    user_a_id = uuid4()
    user_b_id = uuid4()
    poliza_a_id = uuid4()
    poliza_b_id = uuid4()

    suffix = tenant_a_id.hex[:8]
    user_a_email = f"rls-auth-a-{suffix}@visioperitaje.ar"
    user_b_email = f"rls-auth-b-{suffix}@visioperitaje.ar"
    password = "RlsPassword#2026"
    pw_hash = hash_password(password)
    now = datetime.now(UTC)

    restricted_url = (
        make_url(base_settings.async_database_url)
        .set(username=role_name, password=role_password)
        .render_as_string(hide_password=False)
    )
    restricted_settings = Settings(
        app_env="test",
        database_url=restricted_url,
        redis_url=base_settings.redis_url,
        jwt_secret_key="rls-test-jwt-secret-key-at-least-32-chars",
    )
    app = create_app(restricted_settings)

    @app.get("/_rls-probe/polizas")
    async def list_visible_polizas(
        current_user: User = Depends(get_current_user),
        db=Depends(get_tenant_db_session),
    ) -> dict[str, object]:
        current_guc = (
            await db.execute(text("SELECT current_setting('app.tenant_id', true)"))
        ).scalar_one()
        poliza_ids = [
            str(pid)
            for pid in (await db.execute(select(Poliza.id))).scalars().all()
        ]
        return {
            "user_id": str(current_user.id),
            "current_tenant_setting": current_guc,
            "poliza_ids": poliza_ids,
        }

    try:
        async with admin_session_factory() as setup_session, setup_session.begin():
            await setup_session.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role_name}') THEN
                            CREATE ROLE {role_name}
                                LOGIN PASSWORD '{role_password}' NOSUPERUSER NOBYPASSRLS;
                        ELSE
                            ALTER ROLE {role_name}
                                WITH LOGIN PASSWORD '{role_password}' NOSUPERUSER NOBYPASSRLS;
                        END IF;
                    END
                    $$;
                    """
                )
            )
            await setup_session.execute(text(f"GRANT USAGE ON SCHEMA public TO {role_name}"))
            await setup_session.execute(
                text(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                    f"TO {role_name}"
                )
            )

            setup_session.add_all(
                [
                    Tenant(
                        id=tenant_a_id,
                        slug=f"rls-auth-a-{suffix}",
                        nombre="Tenant Auth A",
                        activo=True,
                    ),
                    Tenant(
                        id=tenant_b_id,
                        slug=f"rls-auth-b-{suffix}",
                        nombre="Tenant Auth B",
                        activo=True,
                    ),
                    User(
                        id=user_a_id,
                        tenant_id=tenant_a_id,
                        email=user_a_email,
                        password_hash=pw_hash,
                        nombre_completo="Perito Tenant A",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    User(
                        id=user_b_id,
                        tenant_id=tenant_b_id,
                        email=user_b_email,
                        password_hash=pw_hash,
                        nombre_completo="Perito Tenant B",
                        rol=UserRole.PERITO_AUDITOR,
                        activo=True,
                    ),
                    Poliza(
                        id=poliza_a_id,
                        tenant_id=tenant_a_id,
                        numero_poliza=f"POL-AUTH-A-{suffix[:6]}",
                        asegurado_nombre="Asegurado A",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("10000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("120000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                    Poliza(
                        id=poliza_b_id,
                        tenant_id=tenant_b_id,
                        numero_poliza=f"POL-AUTH-B-{suffix[:6]}",
                        asegurado_nombre="Asegurado B",
                        estado=PolizaEstado.VIGENTE,
                        cobertura_tipo="TODO_RIESGO",
                        suma_asegurada=Decimal("14000000.00"),
                        tipo_franquicia=FranquiciaTipo.FIJA,
                        valor_franquicia=Decimal("140000.00"),
                        vigencia_desde=now - timedelta(days=30),
                        vigencia_hasta=now + timedelta(days=335),
                    ),
                ]
            )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                login_a = await client.post(
                    "/v1/auth/login",
                    json={"email": user_a_email, "password": password},
                )
                assert login_a.status_code == 200
                token_a = login_a.json()["access_token"]

                login_b = await client.post(
                    "/v1/auth/login",
                    json={"email": user_b_email, "password": password},
                )
                assert login_b.status_code == 200
                token_b = login_b.json()["access_token"]

                probe_a = await client.get(
                    "/_rls-probe/polizas",
                    headers={"Authorization": f"Bearer {token_a}"},
                )
                assert probe_a.status_code == 200
                data_a = probe_a.json()
                assert UUID(data_a["current_tenant_setting"]) == tenant_a_id
                assert data_a["poliza_ids"] == [str(poliza_a_id)]

                probe_b = await client.get(
                    "/_rls-probe/polizas",
                    headers={"Authorization": f"Bearer {token_b}"},
                )
                assert probe_b.status_code == 200
                data_b = probe_b.json()
                assert UUID(data_b["current_tenant_setting"]) == tenant_b_id
                assert data_b["poliza_ids"] == [str(poliza_b_id)]
    finally:
        async with admin_session_factory() as cleanup_session, cleanup_session.begin():
            await cleanup_session.execute(
                text("DELETE FROM polizas WHERE id IN (:pa, :pb)"),
                {"pa": poliza_a_id, "pb": poliza_b_id},
            )
            await cleanup_session.execute(
                text("DELETE FROM users WHERE id IN (:ua, :ub)"),
                {"ua": user_a_id, "ub": user_b_id},
            )
            await cleanup_session.execute(
                text("DELETE FROM tenants WHERE id IN (:ta, :tb)"),
                {"ta": tenant_a_id, "tb": tenant_b_id},
            )
            await cleanup_session.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role_name}') THEN
                            REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {role_name};
                            REVOKE USAGE ON SCHEMA public FROM {role_name};
                            DROP ROLE {role_name};
                        END IF;
                    END
                    $$;
                    """
                )
            )
        await admin_engine.dispose()


async def test_openapi_documents_auth_endpoints_and_bearer_scheme() -> None:
    """Confirma que /openapi.json expone /v1/auth/login, /v1/auth/me y esquema HTTPBearer."""
    app = create_app(_test_settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/openapi.json")

    assert res.status_code == 200
    spec = res.json()
    assert "/v1/auth/login" in spec["paths"]
    assert "/v1/auth/me" in spec["paths"]
    schemes = spec["components"]["securitySchemes"]
    assert "HTTPBearer" in schemes
    assert schemes["HTTPBearer"]["scheme"] == "bearer"
