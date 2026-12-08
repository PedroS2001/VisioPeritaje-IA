"""Modelos ORM de identidad y aislamiento multi-tenant (Tenant, User)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, String, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TenantScopedMixin, TimestampMixin
from app.models.enums import UserRole, enum_values_sql

if TYPE_CHECKING:
    from app.models.claim import Siniestro


class Tenant(TimestampMixin, Base):
    """Aseguradora / organización aislada mediante Row-Level Security."""

    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    activo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    users: Mapped[list[User]] = relationship(back_populates="tenant")


class User(TenantScopedMixin, TimestampMixin, Base):
    """Usuario autenticado con rol RBAC estricto dentro de un tenant."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"rol IN {enum_values_sql(UserRole)}", name="user_rol_valido"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    nombre_completo: Mapped[str] = mapped_column(String(160), nullable=False)
    rol: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    taller_codigo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    tenant: Mapped[Tenant] = relationship(back_populates="users")
    siniestros_creados: Mapped[list[Siniestro]] = relationship(
        back_populates="creado_por_user",
        foreign_keys="Siniestro.creado_por_user_id",
    )
