"""Motor SQLAlchemy 2 asíncrono, Base declarativa y contexto multi-tenant RLS."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy import DateTime, ForeignKey, MetaData, func, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import Settings, get_settings

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(AsyncAttrs, DeclarativeBase):
    """Clase base declarativa compartida por todos los modelos ORM ACID."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """Columnas de auditoría temporal con zona horaria UTC."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TenantScopedMixin:
    """Columna multi-tenant obligatoria vinculada a tenants.id para aislamiento RLS."""

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


def create_db_engine(settings: Settings | None = None) -> AsyncEngine:
    """Crea el engine asíncrono de SQLAlchemy 2 sobre asyncpg."""
    cfg = settings or get_settings()
    db_url, connect_args = cfg.async_database_url_and_connect_args()
    return create_async_engine(
        db_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        pool_size=cfg.database_pool_size,
        max_overflow=cfg.database_max_overflow,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Construye la fábrica de sesiones asíncronas."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def set_tenant_context(session: AsyncSession, tenant_id: UUID | str) -> UUID:
    """Valida el UUID del tenant y fija app.tenant_id con alcance local a la transacción."""
    parsed = tenant_id if isinstance(tenant_id, UUID) else UUID(str(tenant_id).strip())
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": str(parsed)},
    )
    return parsed


async def set_auth_lookup_email(session: AsyncSession, email: str) -> str:
    """Limpia app.tenant_id y habilita el lookup pre-auth acotado por app.auth_lookup_email."""
    normalized = email.strip().lower()
    if not normalized:
        raise ValueError("El email de autenticación no puede estar vacío.")
    await session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    await session.execute(
        text("SELECT set_config('app.auth_lookup_email', :email, true)"),
        {"email": normalized},
    )
    return normalized


async def clear_auth_lookup_email(session: AsyncSession) -> None:
    """Limpia app.auth_lookup_email en la transacción actual."""
    await session.execute(text("SELECT set_config('app.auth_lookup_email', '', true)"))


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Dependencia FastAPI que entrega una AsyncSession con contexto RLS cuando aplica."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "db_session_factory", None
    )
    if session_factory is None:
        raise RuntimeError("db_session_factory no inicializado en app.state")

    async with session_factory() as session:
        tenant_id = getattr(request.state, "tenant_id", None)
        if tenant_id is not None:
            await set_tenant_context(session, tenant_id)
        try:
            yield session
            if session.in_transaction():
                await session.commit()
        except Exception:
            if session.in_transaction():
                await session.rollback()
            raise


@asynccontextmanager
async def tenant_session(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID | str,
) -> AsyncIterator[AsyncSession]:
    """Context manager transaccional que inyecta SET LOCAL app.tenant_id al abrir."""
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, tenant_id)
        yield session
