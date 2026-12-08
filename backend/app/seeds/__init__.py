"""Paquete de carga inicial idempotente (Baremo CESVI, VIN y casos demo)."""

from app.seeds.seed_data import (
    DEMO_TENANT_ID,
    DEMO_TENANT_SLUG,
    DEMO_USERS_CREDENTIALS,
    seed_demo_data,
)

__all__ = [
    "DEMO_TENANT_ID",
    "DEMO_TENANT_SLUG",
    "DEMO_USERS_CREDENTIALS",
    "seed_demo_data",
]
