"""Esquemas Pydantic v2 cerrados para autenticación JWT y perfil de usuario."""

from __future__ import annotations

import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import UserRole
from app.models.identity import Tenant, User

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LoginRequest(BaseModel):
    """Credenciales de ingreso para emisión de JWT."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_and_validate_email(cls, value: str) -> str:
        """Normaliza a minúsculas y valida sintaxis básica de correo electrónico."""
        normalized = value.strip().lower()
        if not _EMAIL_RE.match(normalized):
            raise ValueError("El formato del correo electrónico no es válido.")
        return normalized


class AuthenticatedUserResponse(BaseModel):
    """Perfil del usuario autenticado devuelto por /v1/auth/login y /v1/auth/me."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    tenant_id: UUID
    tenant_slug: str
    tenant_nombre: str
    email: str
    nombre_completo: str
    rol: UserRole
    taller_codigo: str | None = None
    activo: bool

    @classmethod
    def from_user(
        cls,
        user: User,
        tenant: Tenant | None = None,
    ) -> AuthenticatedUserResponse:
        """Construye el contrato de salida a partir del ORM User y su Tenant."""
        resolved_tenant = tenant or user.tenant
        if resolved_tenant is None:
            raise ValueError("El usuario autenticado no tiene un tenant cargado.")
        return cls(
            id=user.id,
            tenant_id=user.tenant_id,
            tenant_slug=resolved_tenant.slug,
            tenant_nombre=resolved_tenant.nombre,
            email=user.email,
            nombre_completo=user.nombre_completo,
            rol=UserRole(user.rol),
            taller_codigo=user.taller_codigo,
            activo=user.activo,
        )


class TokenResponse(BaseModel):
    """Respuesta estándar Bearer JWT tras autenticación exitosa."""

    model_config = ConfigDict(extra="forbid")

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: AuthenticatedUserResponse
