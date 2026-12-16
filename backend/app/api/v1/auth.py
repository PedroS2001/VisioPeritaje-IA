"""Endpoints de autenticación JWT y perfil del usuario autenticado."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import (
    clear_auth_lookup_email,
    get_db_session,
    set_auth_lookup_email,
    set_tenant_context,
)
from app.core.rate_limit import (
    enforce_ip_rate_limit,
    extract_client_ip,
    get_rate_limiter,
    hash_identifier,
)
from app.core.security import (
    create_access_token,
    get_current_user,
    verify_dummy_password,
    verify_password,
)
from app.models.enums import UserRole
from app.models.identity import Tenant, User
from app.schemas.auth import AuthenticatedUserResponse, LoginRequest, TokenResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


def _invalid_credentials() -> HTTPException:
    """Devuelve HTTP 401 uniforme sin revelar si el usuario existe o está inactivo."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas.",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """Autentica al usuario contra PostgreSQL RLS y emite un Bearer JWT."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    await enforce_ip_rate_limit(
        request,
        scope="auth_login_ip",
        limit=settings.rate_limit_login_per_minute,
        window_seconds=60,
    )
    limiter = get_rate_limiter(request)
    fail_id = f"{extract_client_ip(request, settings)}:{hash_identifier(payload.email)}"
    await limiter.ensure_not_blocked(
        scope="auth_login_fail",
        identifier=fail_id,
        limit=settings.rate_limit_login_failures_per_minute,
        window_seconds=60,
        request=request,
    )

    normalized_email = await set_auth_lookup_email(db, payload.email)
    user = (
        await db.execute(select(User).where(func.lower(User.email) == normalized_email))
    ).scalar_one_or_none()

    if user is None:
        verify_dummy_password(payload.password)
        await limiter.check(
            scope="auth_login_fail",
            identifier=fail_id,
            limit=settings.rate_limit_login_failures_per_minute,
            window_seconds=60,
        )
        logger.warning(
            "Intento de login fallido: usuario no encontrado (%s)",
            normalized_email,
            extra={"event": "auth_login_failed"},
        )
        raise _invalid_credentials()

    if not verify_password(payload.password, user.password_hash) or not user.activo:
        await limiter.check(
            scope="auth_login_fail",
            identifier=fail_id,
            limit=settings.rate_limit_login_failures_per_minute,
            window_seconds=60,
        )
        logger.warning(
            "Intento de login fallido: credenciales inválidas o usuario inactivo (%s)",
            normalized_email,
            extra={"event": "auth_login_failed", "user_id": str(user.id)},
        )
        raise _invalid_credentials()

    await clear_auth_lookup_email(db)
    await set_tenant_context(db, user.tenant_id)

    tenant = (
        await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    ).scalar_one_or_none()
    if tenant is None or not tenant.activo:
        await limiter.check(
            scope="auth_login_fail",
            identifier=fail_id,
            limit=settings.rate_limit_login_failures_per_minute,
            window_seconds=60,
        )
        logger.warning(
            "Intento de login fallido: tenant inactivo o inexistente (%s)",
            str(user.tenant_id),
            extra={"event": "auth_login_failed", "user_id": str(user.id)},
        )
        raise _invalid_credentials()

    token, expires_in = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        rol=UserRole(user.rol),
        email=user.email,
        taller_codigo=user.taller_codigo,
        settings=settings,
    )

    logger.info(
        "Login JWT exitoso para usuario %s",
        user.email,
        extra={
            "event": "auth_login_success",
            "user_id": str(user.id),
            "tenant_id": str(user.tenant_id),
            "rol": user.rol,
        },
    )

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
        user=AuthenticatedUserResponse.from_user(user, tenant=tenant),
    )


@router.get("/me", response_model=AuthenticatedUserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> AuthenticatedUserResponse:
    """Devuelve la identidad y rol vigentes del usuario autenticado."""
    return AuthenticatedUserResponse.from_user(current_user)
