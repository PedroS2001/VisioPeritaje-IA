"""Esquemas Pydantic v2 para liquidación determinística CESVI, ajustes, sign-off ERP y SLA."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import (
    FranquiciaTipo,
    ItemAuditStatus,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    SiniestroEstado,
    TechnicalAction,
    UserRole,
)

_QUANT_2 = Decimal("0.01")


def _quantize_decimal(value: Decimal) -> Decimal:
    """Cuantiza importes, horas, paños y porcentajes a 2 decimales con ROUND_HALF_UP."""
    if not value.is_finite():
        raise ValueError("El valor numérico debe ser finito (no se admite Infinity ni NaN).")
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


class SlaSemaphoreStatus(StrEnum):
    """Semáforo legal del plazo improrrogable de 30 días (Art. 56 Ley 17.418)."""

    VERDE = "VERDE"
    AMARILLO = "AMARILLO"
    ROJO = "ROJO"
    VENCIDO = "VENCIDO"


class SignOffDecision(StrEnum):
    """Decisión humana final del perito auditor o gerencia antifraude."""

    APROBAR = "APROBAR"
    RECHAZAR = "RECHAZAR"
    CONFIRMAR_DESTRUCCION_TOTAL = "CONFIRMAR_DESTRUCCION_TOTAL"


class SlaArt56StatusResponse(BaseModel):
    """Estado del plazo legal Art. 56 Ley 17.418 para un siniestro."""

    model_config = ConfigDict(extra="forbid")

    fecha_denuncia: datetime
    sla_vencimiento_art56: datetime
    dias_restantes: int
    plazo_legal_dias: int = 30
    semaforo: SlaSemaphoreStatus
    vencido: bool


class SettlementAuditLineItem(BaseModel):
    """Renglón auditado ítem por ítem comparando presupuesto de taller vs. baremo CESVI/VIN."""

    model_config = ConfigDict(extra="forbid")

    codigo_pieza: PieceCode
    display_name: str
    status: ItemAuditStatus
    accion_cotizada: TechnicalAction | None = None
    accion_oficial: TechnicalAction | None = None
    severidad_fisica: PhysicalSeverity | None = None
    horas_chapa_cotizadas: Decimal
    horas_chapa_baremo: Decimal
    panos_pintura_cotizados: Decimal
    panos_pintura_baremo: Decimal
    costo_repuesto_cotizado: Decimal
    costo_repuesto_oem_ars: Decimal
    numero_parte_oem: str | None = None
    costo_mano_obra_baremo_ars: Decimal
    cotizado_ars: Decimal
    homologado_ars: Decimal
    desvio_ars: Decimal
    presente_en_inspeccion_previa: bool
    ajuste_manual_aplicado: bool = False
    nota: str

    @field_validator(
        "horas_chapa_cotizadas",
        "horas_chapa_baremo",
        "panos_pintura_cotizados",
        "panos_pintura_baremo",
        "costo_repuesto_cotizado",
        "costo_repuesto_oem_ars",
        "costo_mano_obra_baremo_ars",
        "cotizado_ars",
        "homologado_ars",
        "desvio_ars",
    )
    @classmethod
    def _quantize_fields(cls, value: Decimal) -> Decimal:
        return _quantize_decimal(value)


class SettlementCalculateRequest(BaseModel):
    """Parámetros opcionales para disparar el motor determinístico de liquidación."""

    model_config = ConfigDict(extra="forbid")

    dictamen_ia_id: UUID | None = None
    presupuesto_taller_id: UUID | None = None


class SettlementItemAdjustmentInput(BaseModel):
    """Ajuste manual humano sobre una pieza específica de la liquidación."""

    model_config = ConfigDict(extra="forbid")

    codigo_pieza: PieceCode
    horas_chapa_baremo: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("200.00"), allow_inf_nan=False
    )
    panos_pintura_baremo: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("30.00"), allow_inf_nan=False
    )
    costo_repuesto_oem_ars: Decimal | None = Field(
        default=None,
        ge=Decimal("0.00"),
        le=Decimal("1000000000.00"),
        allow_inf_nan=False,
    )
    excluir_item: bool = False
    nota_ajuste: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _ensure_at_least_one_change(self) -> SettlementItemAdjustmentInput:
        if (
            self.horas_chapa_baremo is None
            and self.panos_pintura_baremo is None
            and self.costo_repuesto_oem_ars is None
            and not self.excluir_item
        ):
            raise ValueError(
                "Cada ajuste de pieza debe modificar horas, paños, repuesto o marcar excluir_item."
            )
        return self

    @field_validator("horas_chapa_baremo", "panos_pintura_baremo", "costo_repuesto_oem_ars")
    @classmethod
    def _quantize_optional_amounts(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return _quantize_decimal(value)

    @field_validator("nota_ajuste")
    @classmethod
    def _strip_nota(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class SettlementAdjustRequest(BaseModel):
    """Solicitud auditada de ajuste manual de horas, paños o repuestos."""

    model_config = ConfigDict(extra="forbid")

    motivo: str = Field(min_length=5, max_length=1000)
    ajustes: list[SettlementItemAdjustmentInput] = Field(min_length=1, max_length=30)

    @field_validator("motivo")
    @classmethod
    def _clean_motivo(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("El motivo del ajuste manual debe tener al menos 5 caracteres.")
        return cleaned

    @model_validator(mode="after")
    def _ensure_unique_pieces(self) -> SettlementAdjustRequest:
        seen: set[PieceCode] = set()
        for item in self.ajustes:
            if item.codigo_pieza in seen:
                raise ValueError(
                    f"No se permite duplicar ajustes para la pieza '{item.codigo_pieza.value}'."
                )
            seen.add(item.codigo_pieza)
        return self


class SettlementSignOffRequest(BaseModel):
    """Aprobación, rechazo o confirmación de Destrucción Total (Human-in-the-Loop)."""

    model_config = ConfigDict(extra="forbid")

    decision: SignOffDecision
    motivo: str | None = Field(default=None, max_length=1000)
    codigo_taller_asignado: str | None = Field(default=None, max_length=64)

    @field_validator("motivo", "codigo_taller_asignado")
    @classmethod
    def _clean_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _validate_decision_rules(self) -> SettlementSignOffRequest:
        if self.decision == SignOffDecision.RECHAZAR:
            if not self.motivo or len(self.motivo) < 5:
                raise ValueError(
                    "Debe informar un 'motivo' de al menos 5 caracteres al rechazar la liquidación."
                )
        return self


class FraudClearRequest(BaseModel):
    """Solicitud auditada de absolución de falso positivo antifraude EXC-03."""

    model_config = ConfigDict(extra="forbid")

    motivo: str = Field(min_length=20, max_length=1000)

    @field_validator("motivo")
    @classmethod
    def _clean_motivo(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 20:
            raise ValueError(
                "Debe informar una justificación antifraude de al menos 20 caracteres visibles."
            )
        return cleaned


class FraudRejectRequest(BaseModel):
    """Solicitud auditada de confirmación de fraude y rechazo definitivo del siniestro."""

    model_config = ConfigDict(extra="forbid")

    motivo: str = Field(min_length=20, max_length=1000)

    @field_validator("motivo")
    @classmethod
    def _clean_motivo(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 20:
            raise ValueError(
                "Debe informar un motivo de rechazo por fraude de al menos 20 caracteres visibles."
            )
        return cleaned


class SettlementResponse(BaseModel):
    """Respuesta completa de la liquidación oficial determinística ACID."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    siniestro_id: UUID
    numero_siniestro: str
    estado_siniestro: SiniestroEstado
    estado_liquidacion: LiquidacionEstado
    dictamen_ia_id: UUID | None = None
    presupuesto_taller_id: UUID | None = None
    total_presupuesto_taller: Decimal
    total_baremo_cesvi: Decimal
    ahorro_sobreprecio_detectado: Decimal
    tipo_franquicia: FranquiciaTipo
    valor_franquicia_poliza: Decimal
    monto_franquicia_aplicada: Decimal
    monto_a_indemnizar_neto: Decimal
    suma_asegurada_referencia: Decimal
    ratio_destruccion_total_pct: Decimal
    es_destruccion_total: bool
    bloqueada_por_fraude: bool
    twin_claim_id: UUID | None = None
    sla_art56: SlaArt56StatusResponse
    desglose_auditoria: list[SettlementAuditLineItem]
    aprobado_por_user_id: UUID | None = None
    aprobado_en: datetime | None = None
    erp_payload_json: dict[str, Any] | None = None
    audit_log_id: UUID | None = None

    @field_validator(
        "total_presupuesto_taller",
        "total_baremo_cesvi",
        "ahorro_sobreprecio_detectado",
        "valor_franquicia_poliza",
        "monto_franquicia_aplicada",
        "monto_a_indemnizar_neto",
        "suma_asegurada_referencia",
        "ratio_destruccion_total_pct",
    )
    @classmethod
    def _quantize_totals(cls, value: Decimal) -> Decimal:
        return _quantize_decimal(value)


class ClaimAuditLogItemResponse(BaseModel):
    """Evento cronológico inmutable de AuditLog asociado a un siniestro."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    siniestro_id: UUID | None = None
    entidad: str
    entidad_id: str
    accion: str
    motivo: str | None = None
    user_id: UUID | None = None
    user_email: str | None = None
    user_nombre: str | None = None
    user_rol: UserRole | None = None
    valores_anteriores_json: dict[str, Any] | None = None
    valores_nuevos_json: dict[str, Any] | None = None
    request_id: str | None = None
    ip_origen: str | None = None
    created_at: datetime


class ClaimAuditLogListResponse(BaseModel):
    """Listado cronológico descendente de eventos AuditLog de un siniestro."""

    model_config = ConfigDict(extra="forbid")

    siniestro_id: UUID
    items: list[ClaimAuditLogItemResponse]
    total: int
