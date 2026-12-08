"""Núcleo de seguridad OWASP: hashing Argon2id, JWT, RBAC y sesión multi-tenant RLS."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.database import set_tenant_context
from app.models.enums import UserRole
from app.models.identity import User

_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

bearer_scheme = HTTPBearer(auto_error=False)


class AuthTokenError(Exception):
    """Error al validar o decodificar un token JWT de acceso."""


@dataclass(frozen=True, slots=True)
class TokenPayload:
    """Claims tipados extraídos de un JWT válido."""

    user_id: UUID
    tenant_id: UUID
    rol: UserRole
    email: str
    taller_codigo: str | None
    jti: str
    iat: datetime
    exp: datetime


def hash_password(plain_password: str) -> str:
    """Genera un hash Argon2id seguro para almacenar en PostgreSQL."""
    if not plain_password:
        raise ValueError("La contraseña no puede estar vacía.")
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verifica una contraseña en texto plano contra un hash Argon2id."""
    if not plain_password or not password_hash:
        return False
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, plain_password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Indica si el hash almacenado debe re-hashearse con los parámetros actuales."""
    try:
        return bool(_PASSWORD_HASHER.check_needs_rehash(password_hash))
    except InvalidHashError:
        return True


@lru_cache(maxsize=1)
def _get_dummy_password_hash() -> str:
    """Genera y cachea un hash dummy Argon2id para mitigación de timing attacks."""
    return _PASSWORD_HASHER.hash("visio-timing-mitigation-dummy-secret")


def verify_dummy_password(plain_password: str) -> None:
    """Ejecuta verificación Argon2id constante cuando el correo no existe."""
    verify_password(plain_password or "dummy", _get_dummy_password_hash())


def create_access_token(
    *,
    user_id: UUID,
    tenant_id: UUID,
    rol: UserRole,
    email: str,
    taller_codigo: str | None = None,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> tuple[str, int]:
    """Firma un JWT de acceso HS256 con claims de usuario, rol y tenant_id."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    lifetime = expires_delta if expires_delta is not None else timedelta(
        minutes=cfg.jwt_access_token_expire_minutes
    )
    expires_in = max(0, int(lifetime.total_seconds()))
    exp = now + lifetime

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "rol": rol.value,
        "email": email,
        "taller_codigo": taller_codigo,
        "type": "access",
        "jti": uuid4().hex,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str, settings: Settings | None = None) -> TokenPayload:
    """Valida firma, algoritmo, expiración y estructura del JWT de acceso."""
    if not token or not token.strip():
        raise AuthTokenError("Token vacío.")
    cfg = settings or get_settings()
    try:
        raw = jwt.decode(
            token.strip(),
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "tenant_id", "rol", "exp", "iat", "type"]},
        )
        if raw.get("type") != "access":
            raise AuthTokenError("Tipo de token inválido.")
        user_id = UUID(str(raw["sub"]))
        tenant_id = UUID(str(raw["tenant_id"]))
        rol = UserRole(str(raw["rol"]))
        email = str(raw.get("email", ""))
        taller_raw = raw.get("taller_codigo")
        taller_codigo = str(taller_raw) if taller_raw is not None else None
        jti = str(raw.get("jti", ""))
        iat = datetime.fromtimestamp(int(raw["iat"]), tz=UTC)
        exp = datetime.fromtimestamp(int(raw["exp"]), tz=UTC)
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise AuthTokenError("Token inválido o expirado.") from exc

    return TokenPayload(
        user_id=user_id,
        tenant_id=tenant_id,
        rol=rol,
        email=email,
        taller_codigo=taller_codigo,
        jti=jti,
        iat=iat,
        exp=exp,
    )


def _unauthorized(detail: str = "No autenticado o token inválido.") -> HTTPException:
    """Construye HTTP 401 estándar con cabecera WWW-Authenticate: Bearer."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_token_payload(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> TokenPayload:
    """Extrae y valida el Bearer JWT, propagando tenant_id/user_id al Request."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    token = credentials.credentials.strip()
    if not token:
        raise _unauthorized()

    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    try:
        payload = decode_access_token(token, settings=settings)
    except AuthTokenError as exc:
        raise _unauthorized() from exc

    request.state.tenant_id = payload.tenant_id
    request.state.user_id = payload.user_id
    request.state.user_role = payload.rol
    return payload


async def get_tenant_db_session(
    request: Request,
    token_payload: TokenPayload = Depends(get_token_payload),
) -> AsyncIterator[AsyncSession]:
    """Entrega una AsyncSession con SET LOCAL app.tenant_id inyectado desde el JWT."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "db_session_factory", None
    )
    if session_factory is None:
        raise RuntimeError("db_session_factory no inicializado en app.state")

    async with session_factory() as session:
        await set_tenant_context(session, token_payload.tenant_id)
        try:
            yield session
            if session.in_transaction():
                await session.commit()
        except Exception:
            if session.in_transaction():
                await session.rollback()
            raise


async def get_current_user(
    token_payload: TokenPayload = Depends(get_token_payload),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> User:
    """Carga el usuario autenticado en PostgreSQL bajo contexto RLS y verifica vigencia."""
    stmt = (
        select(User)
        .options(selectinload(User.tenant))
        .where(
            User.id == token_payload.user_id,
            User.tenant_id == token_payload.tenant_id,
        )
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if (
        user is None
        or not user.activo
        or user.tenant is None
        or not user.tenant.activo
        or user.rol != token_payload.rol.value
    ):
        raise _unauthorized("Sesión inválida o usuario inactivo.")
    return user


def require_roles(
    *allowed_roles: UserRole,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """Genera una dependencia RBAC que exige alguno de los roles permitidos (HTTP 403)."""
    if not allowed_roles:
        raise ValueError("require_roles requiere al menos un rol permitido.")
    allowed_set = frozenset(allowed_roles)

    async def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        try:
            user_role = UserRole(current_user.rol)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tiene permisos suficientes para acceder a este recurso.",
            ) from exc
        if user_role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tiene permisos suficientes para acceder a este recurso.",
            )
        return current_user

    return _role_guard
