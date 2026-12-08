"""Registro central de modelos ORM ACID y enumeraciones del dominio."""

from app.core.database import Base
from app.models.ai_assessment import DeteccionPiezaIA, DictamenPericialIA
from app.models.catalog import BaremoCesvi, CatalogoRepuestosVin
from app.models.claim import FotoSiniestro, ItemPresupuestoTaller, PresupuestoTaller, Siniestro
from app.models.enums import (
    AnguloFoto,
    FranquiciaTipo,
    ItemAuditStatus,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    PolizaEstado,
    SiniestroEstado,
    TechnicalAction,
    UserRole,
    VlmModelTier,
    enum_values_sql,
)
from app.models.identity import Tenant, User
from app.models.policy import FotoInspeccionPrevia, Poliza, Vehiculo
from app.models.settlement import AuditLog, LiquidacionOficial

TENANT_SCOPED_TABLES: tuple[str, ...] = (
    "users",
    "polizas",
    "vehiculos",
    "fotos_inspeccion_previa",
    "siniestros",
    "fotos_siniestro",
    "presupuestos_taller",
    "items_presupuesto_taller",
    "dictamenes_periciales_ia",
    "detecciones_pieza_ia",
    "baremo_cesvi",
    "catalogo_repuestos_vin",
    "liquidaciones_oficiales",
    "audit_logs",
)

__all__ = [
    "AnguloFoto",
    "AuditLog",
    "BaremoCesvi",
    "Base",
    "CatalogoRepuestosVin",
    "DeteccionPiezaIA",
    "DictamenPericialIA",
    "FotoInspeccionPrevia",
    "FotoSiniestro",
    "FranquiciaTipo",
    "ItemAuditStatus",
    "ItemPresupuestoTaller",
    "LiquidacionEstado",
    "LiquidacionOficial",
    "PhysicalSeverity",
    "PieceCode",
    "Poliza",
    "PolizaEstado",
    "PresupuestoTaller",
    "Siniestro",
    "SiniestroEstado",
    "TENANT_SCOPED_TABLES",
    "TechnicalAction",
    "Tenant",
    "User",
    "UserRole",
    "Vehiculo",
    "VlmModelTier",
    "enum_values_sql",
]
