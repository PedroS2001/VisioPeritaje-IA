"""Esquemas Pydantic v2 para ABM administrativo de Baremo CESVI, OEM por VIN y Usuarios."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import PhysicalSeverity, PieceCode, TechnicalAction, UserRole

_QUANT_2 = Decimal("0.01")
_MAX_DECIMAL_14_2 = Decimal("999999999999.99")
_VIN_PREFIX_RE = re.compile(r"^[A-Z0-9]{8}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _quantize_non_negative_decimal(value: Any, *, field_name: str) -> Decimal:
    """Normaliza y cuantiza un valor Decimal no negativo a 2 decimales (ROUND_HALF_UP)."""
    if isinstance(value, bool):
        raise ValueError(f"El campo {field_name} debe ser numérico y no booleano.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except Exception as exc:
        raise ValueError(f"El campo {field_name} no tiene un formato numérico válido.") from exc
    if not dec.is_finite():
        raise ValueError(f"El campo {field_name} debe ser finito.")
    if dec < Decimal("0.00"):
        raise ValueError(f"El campo {field_name} no puede ser negativo.")
    if dec > _MAX_DECIMAL_14_2:
        raise ValueError(f"El campo {field_name} excede el límite permitido NUMERIC(14,2).")
    return dec.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _clean_optional_text(value: str | None, *, max_length: int) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > max_length:
        raise ValueError(f"El texto supera la longitud máxima de {max_length} caracteres.")
    return trimmed


class BaremoRuleResponse(BaseModel):
    """Regla unitaria del baremo CESVI para una pieza y severidad física."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    codigo_pieza: PieceCode
    severidad_dano: PhysicalSeverity
    accion_oficial: TechnicalAction
    horas_chapa_baremo: Decimal
    panos_pintura_baremo: Decimal
    tarifa_hora_chapa_ars: Decimal
    tarifa_pano_pintura_ars: Decimal
    version_baremo: str
    vigente: bool
    created_at: datetime
    updated_at: datetime


class BaremoRuleListResponse(BaseModel):
    """Listado de reglas CESVI del tenant con versiones disponibles."""

    model_config = ConfigDict(extra="forbid")

    items: list[BaremoRuleResponse]
    total: int
    versions: list[str]
    active_version: str | None = None


class BaremoRuleCreateRequest(BaseModel):
    """Solicitud de alta manual de una regla del baremo CESVI."""

    model_config = ConfigDict(extra="forbid")

    codigo_pieza: PieceCode
    severidad_dano: PhysicalSeverity
    accion_oficial: TechnicalAction
    horas_chapa_baremo: Decimal
    panos_pintura_baremo: Decimal
    tarifa_hora_chapa_ars: Decimal
    tarifa_pano_pintura_ars: Decimal
    version_baremo: str = Field(..., min_length=1, max_length=32)
    vigente: bool = True
    motivo: str | None = Field(default=None, max_length=500)

    @field_validator("version_baremo")
    @classmethod
    def _validate_version(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed or len(trimmed) > 32:
            raise ValueError("version_baremo debe tener entre 1 y 32 caracteres.")
        return trimmed

    @field_validator(
        "horas_chapa_baremo",
        "panos_pintura_baremo",
        "tarifa_hora_chapa_ars",
        "tarifa_pano_pintura_ars",
        mode="before",
    )
    @classmethod
    def _validate_decimals(cls, value: Any, info: Any) -> Decimal:
        return _quantize_non_negative_decimal(value, field_name=info.field_name)

    @field_validator("motivo")
    @classmethod
    def _validate_motivo(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=500)


class BaremoRuleUpdateRequest(BaseModel):
    """Actualización parcial auditada de una regla CESVI existente."""

    model_config = ConfigDict(extra="forbid")

    accion_oficial: TechnicalAction | None = None
    horas_chapa_baremo: Decimal | None = None
    panos_pintura_baremo: Decimal | None = None
    tarifa_hora_chapa_ars: Decimal | None = None
    tarifa_pano_pintura_ars: Decimal | None = None
    vigente: bool | None = None
    motivo: str | None = Field(default=None, max_length=500)

    @field_validator(
        "horas_chapa_baremo",
        "panos_pintura_baremo",
        "tarifa_hora_chapa_ars",
        "tarifa_pano_pintura_ars",
        mode="before",
    )
    @classmethod
    def _validate_optional_decimals(cls, value: Any, info: Any) -> Decimal | None:
        if value is None:
            return None
        return _quantize_non_negative_decimal(value, field_name=info.field_name)

    @field_validator("motivo")
    @classmethod
    def _validate_motivo(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=500)

    @model_validator(mode="after")
    def _require_any_change(self) -> BaremoRuleUpdateRequest:
        if all(
            getattr(self, field) is None
            for field in (
                "accion_oficial",
                "horas_chapa_baremo",
                "panos_pintura_baremo",
                "tarifa_hora_chapa_ars",
                "tarifa_pano_pintura_ars",
                "vigente",
            )
        ):
            raise ValueError("Debe informar al menos un campo de la regla CESVI para actualizar.")
        return self


class BaremoBulkTariffUpdateRequest(BaseModel):
    """Ajuste masivo de tarifas ARS de hora chapa y/o paño pintura sobre reglas vigentes."""

    model_config = ConfigDict(extra="forbid")

    tarifa_hora_chapa_ars: Decimal | None = None
    tarifa_pano_pintura_ars: Decimal | None = None
    version_baremo: str | None = Field(default=None, max_length=32)
    motivo: str = Field(..., min_length=5, max_length=500)

    @field_validator("tarifa_hora_chapa_ars", "tarifa_pano_pintura_ars", mode="before")
    @classmethod
    def _validate_tariffs(cls, value: Any, info: Any) -> Decimal | None:
        if value is None:
            return None
        return _quantize_non_negative_decimal(value, field_name=info.field_name)

    @field_validator("version_baremo")
    @classmethod
    def _validate_version(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=32)

    @field_validator("motivo")
    @classmethod
    def _validate_motivo(cls, value: str) -> str:
        trimmed = value.strip()
        if len(trimmed) < 5:
            raise ValueError("El motivo debe tener al menos 5 caracteres.")
        return trimmed

    @model_validator(mode="after")
    def _require_any_tariff(self) -> BaremoBulkTariffUpdateRequest:
        if self.tarifa_hora_chapa_ars is None and self.tarifa_pano_pintura_ars is None:
            raise ValueError(
                "Debe especificar tarifa_hora_chapa_ars y/o tarifa_pano_pintura_ars."
            )
        return self


class BaremoBulkTariffUpdateResponse(BaseModel):
    """Resultado de actualización masiva de tarifas CESVI."""

    model_config = ConfigDict(extra="forbid")

    updated_count: int
    version_baremo: str | None = None
    tarifa_hora_chapa_ars: Decimal | None = None
    tarifa_pano_pintura_ars: Decimal | None = None
    updated_at: datetime


class BaremoExcelImportErrorRow(BaseModel):
    """Detalle estructurado de error por fila y columna al importar un Excel CESVI."""

    model_config = ConfigDict(extra="forbid")

    row: int
    column: str
    message: str


class BaremoExcelImportResponse(BaseModel):
    """Resumen auditado tras importar un archivo Excel oficial de baremo CESVI."""

    model_config = ConfigDict(extra="forbid")

    version_baremo: str
    filename: str
    total_rows_processed: int
    inserted_count: int
    updated_count: int
    deactivated_previous_count: int
    replace_active_version: bool
    imported_at: datetime


class OemPartResponse(BaseModel):
    """Repuesto OEM oficial indexado por prefijo VIN (WMI + VDS) y pieza."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    vin_prefijo_wmi_vds: str
    marca: str
    modelo: str
    anio: int
    codigo_pieza: PieceCode
    numero_parte_oem: str
    descripcion_oem: str
    precio_lista_oem_ars: Decimal
    disponibilidad_stock: bool
    created_at: datetime
    updated_at: datetime


class OemPartListResponse(BaseModel):
    """Listado de repuestos OEM del tenant."""

    model_config = ConfigDict(extra="forbid")

    items: list[OemPartResponse]
    total: int


class OemPartCreateRequest(BaseModel):
    """Solicitud de alta de un repuesto oficial OEM por prefijo VIN."""

    model_config = ConfigDict(extra="forbid")

    vin_prefijo_wmi_vds: str = Field(..., min_length=8, max_length=8)
    marca: str = Field(..., min_length=1, max_length=64)
    modelo: str = Field(..., min_length=1, max_length=80)
    anio: int = Field(..., ge=1950, le=2100)
    codigo_pieza: PieceCode
    numero_parte_oem: str = Field(..., min_length=1, max_length=64)
    descripcion_oem: str = Field(..., min_length=1, max_length=240)
    precio_lista_oem_ars: Decimal
    disponibilidad_stock: bool = True
    motivo: str | None = Field(default=None, max_length=500)

    @field_validator("vin_prefijo_wmi_vds")
    @classmethod
    def _validate_vin_prefix(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not _VIN_PREFIX_RE.fullmatch(normalized):
            raise ValueError(
                "vin_prefijo_wmi_vds debe contener exactamente 8 caracteres alfanuméricos."
            )
        return normalized

    @field_validator("marca", "modelo", "numero_parte_oem", "descripcion_oem")
    @classmethod
    def _validate_required_strings(cls, value: str, info: Any) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError(f"El campo {info.field_name} es obligatorio.")
        return trimmed

    @field_validator("precio_lista_oem_ars", mode="before")
    @classmethod
    def _validate_price(cls, value: Any) -> Decimal:
        return _quantize_non_negative_decimal(value, field_name="precio_lista_oem_ars")

    @field_validator("motivo")
    @classmethod
    def _validate_motivo(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=500)


class OemPartUpdateRequest(BaseModel):
    """Actualización parcial auditada de un repuesto OEM existente."""

    model_config = ConfigDict(extra="forbid")

    marca: str | None = Field(default=None, min_length=1, max_length=64)
    modelo: str | None = Field(default=None, min_length=1, max_length=80)
    anio: int | None = Field(default=None, ge=1950, le=2100)
    numero_parte_oem: str | None = Field(default=None, min_length=1, max_length=64)
    descripcion_oem: str | None = Field(default=None, min_length=1, max_length=240)
    precio_lista_oem_ars: Decimal | None = None
    disponibilidad_stock: bool | None = None
    motivo: str | None = Field(default=None, max_length=500)

    @field_validator("marca", "modelo", "numero_parte_oem", "descripcion_oem")
    @classmethod
    def _validate_optional_strings(cls, value: str | None, info: Any) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            raise ValueError(f"El campo {info.field_name} no puede quedar vacío.")
        return trimmed

    @field_validator("precio_lista_oem_ars", mode="before")
    @classmethod
    def _validate_optional_price(cls, value: Any) -> Decimal | None:
        if value is None:
            return None
        return _quantize_non_negative_decimal(value, field_name="precio_lista_oem_ars")

    @field_validator("motivo")
    @classmethod
    def _validate_motivo(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=500)

    @model_validator(mode="after")
    def _require_any_change(self) -> OemPartUpdateRequest:
        if all(
            getattr(self, field) is None
            for field in (
                "marca",
                "modelo",
                "anio",
                "numero_parte_oem",
                "descripcion_oem",
                "precio_lista_oem_ars",
                "disponibilidad_stock",
            )
        ):
            raise ValueError("Debe informar al menos un campo del repuesto OEM para actualizar.")
        return self


class AdminUserResponse(BaseModel):
    """Representación administrativa de un usuario del tenant sin credenciales sensibles."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    email: str
    nombre_completo: str
    rol: UserRole
    taller_codigo: str | None = None
    activo: bool
    created_at: datetime
    updated_at: datetime


class AdminUserListResponse(BaseModel):
    """Listado de usuarios del tenant."""

    model_config = ConfigDict(extra="forbid")

    items: list[AdminUserResponse]
    total: int


class AdminUserCreateRequest(BaseModel):
    """Solicitud de alta de un usuario dentro del tenant actual."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    nombre_completo: str = Field(..., min_length=2, max_length=160)
    rol: UserRole
    taller_codigo: str | None = Field(default=None, max_length=64)
    activo: bool = True

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_RE.fullmatch(normalized):
            raise ValueError("El correo electrónico no tiene un formato válido.")
        return normalized

    @field_validator("nombre_completo")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        trimmed = value.strip()
        if len(trimmed) < 2:
            raise ValueError("nombre_completo debe tener al menos 2 caracteres.")
        return trimmed

    @field_validator("taller_codigo")
    @classmethod
    def _validate_taller_codigo(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=64)

    @model_validator(mode="after")
    def _validate_role_taller_coupling(self) -> AdminUserCreateRequest:
        if self.rol == UserRole.TALLER:
            if not self.taller_codigo:
                raise ValueError(
                    "Los usuarios con rol TALLER requieren taller_codigo obligatorio."
                )
            self.taller_codigo = self.taller_codigo.upper()
        else:
            self.taller_codigo = None
        return self


class AdminUserUpdateRequest(BaseModel):
    """Actualización parcial de usuario (rol, taller, estado activo o reseteo de clave)."""

    model_config = ConfigDict(extra="forbid")

    nombre_completo: str | None = Field(default=None, min_length=2, max_length=160)
    rol: UserRole | None = None
    taller_codigo: str | None = Field(default=None, max_length=64)
    activo: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    motivo: str | None = Field(default=None, max_length=500)

    @field_validator("nombre_completo")
    @classmethod
    def _validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if len(trimmed) < 2:
            raise ValueError("nombre_completo debe tener al menos 2 caracteres.")
        return trimmed

    @field_validator("taller_codigo")
    @classmethod
    def _validate_taller_codigo(cls, value: str | None) -> str | None:
        cleaned = _clean_optional_text(value, max_length=64)
        return cleaned.upper() if cleaned else None

    @field_validator("motivo")
    @classmethod
    def _validate_motivo(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_length=500)

    @model_validator(mode="after")
    def _require_any_change(self) -> AdminUserUpdateRequest:
        if all(
            getattr(self, field) is None
            for field in ("nombre_completo", "rol", "taller_codigo", "activo", "password")
        ):
            raise ValueError("Debe informar al menos un campo del usuario para actualizar.")
        return self
