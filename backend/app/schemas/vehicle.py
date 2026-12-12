"""Esquemas Pydantic v2 para padrón de vehículos asegurados, pólizas vigentes y catálogo OEM."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import FranquiciaTipo
from app.schemas.claim import ClaimPolicyResponse, OnboardingPhotoResponse

_QUANT_2 = Decimal("0.01")
_PATENTE_RE = re.compile(r"^[A-Z0-9-]{5,24}$")
_VIN_RE = re.compile(r"^[A-Z0-9]{8,32}$")

VehicleOemSegment = Literal["HATCHBACK", "SEDAN", "PICKUP_SUV"]


def _quantize_money(value: Decimal) -> Decimal:
    """Cuantiza importes y porcentajes financieros a 2 decimales con ROUND_HALF_UP."""
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _ensure_utc(value: datetime) -> datetime:
    """Normaliza datetimes naive o con offset explícito hacia UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class VehiclePolicyCreateInput(BaseModel):
    """Datos contractuales de la póliza vigente creada junto al vehículo asegurado."""

    model_config = ConfigDict(extra="forbid")

    numero_poliza: str = Field(min_length=3, max_length=64)
    asegurado_nombre: str = Field(min_length=2, max_length=160)
    cobertura_tipo: str = Field(default="TODO_RIESGO_CON_FRANQUICIA", min_length=2, max_length=64)
    suma_asegurada: Decimal = Field(gt=Decimal("0.00"))
    tipo_franquicia: FranquiciaTipo = FranquiciaTipo.FIJA
    valor_franquicia: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    vigencia_desde: datetime | None = None
    vigencia_hasta: datetime | None = None

    @field_validator("numero_poliza")
    @classmethod
    def _normalize_numero_poliza(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 3:
            raise ValueError("El número de póliza debe tener al menos 3 caracteres visibles.")
        return cleaned

    @field_validator("asegurado_nombre")
    @classmethod
    def _clean_asegurado(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("El nombre del asegurado debe tener al menos 2 caracteres visibles.")
        return cleaned

    @field_validator("cobertura_tipo")
    @classmethod
    def _normalize_cobertura(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El tipo de cobertura debe tener al menos 2 caracteres visibles.")
        return cleaned

    @field_validator("suma_asegurada", "valor_franquicia")
    @classmethod
    def _quantize_amounts(cls, value: Decimal) -> Decimal:
        return _quantize_money(value)

    @field_validator("vigencia_desde", "vigencia_hasta")
    @classmethod
    def _normalize_dates(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return _ensure_utc(value)

    @model_validator(mode="after")
    def _validate_policy_terms(self) -> VehiclePolicyCreateInput:
        if (
            self.vigencia_desde is not None
            and self.vigencia_hasta is not None
            and self.vigencia_hasta <= self.vigencia_desde
        ):
            raise ValueError("'vigencia_hasta' debe ser posterior a 'vigencia_desde'.")
        if self.tipo_franquicia in (
            FranquiciaTipo.PORCENTUAL_SUMA,
            FranquiciaTipo.PORCENTUAL_DANO,
        ) and self.valor_franquicia > Decimal("100.00"):
            raise ValueError("El porcentaje de franquicia no puede superar 100.00%.")
        return self


class VehicleCreateRequest(BaseModel):
    """Solicitud de alta atómica de vehículo asegurado, póliza vigente y catálogo OEM."""

    model_config = ConfigDict(extra="forbid")

    patente: str = Field(min_length=5, max_length=24)
    vin: str = Field(min_length=8, max_length=32)
    marca: str = Field(min_length=2, max_length=64)
    modelo: str = Field(min_length=1, max_length=80)
    version: str | None = Field(default=None, max_length=80)
    anio: int = Field(ge=1950, le=2100)
    color: str | None = Field(default=None, max_length=48)
    segmento_oem: VehicleOemSegment = "HATCHBACK"
    poliza: VehiclePolicyCreateInput

    @field_validator("patente")
    @classmethod
    def _normalize_patente(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not _PATENTE_RE.match(cleaned):
            raise ValueError(
                "La patente debe contener entre 5 y 24 caracteres alfanuméricos o guiones."
            )
        return cleaned

    @field_validator("vin")
    @classmethod
    def _normalize_vin(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not _VIN_RE.match(cleaned):
            raise ValueError(
                "El VIN debe contener entre 8 y 32 caracteres alfanuméricos sin espacios."
            )
        return cleaned

    @field_validator("marca")
    @classmethod
    def _clean_marca(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("La marca debe tener al menos 2 caracteres visibles.")
        return cleaned

    @field_validator("modelo")
    @classmethod
    def _clean_modelo(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 1:
            raise ValueError("El modelo es obligatorio.")
        return cleaned

    @field_validator("version", "color")
    @classmethod
    def _clean_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class VehicleSummaryResponse(BaseModel):
    """Resumen de vehículo asegurado con su póliza y estado de catálogo OEM."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    vin: str
    patente: str
    marca: str
    modelo: str
    version: str | None = None
    anio: int
    color: str | None = None
    vehiculo_descripcion: str
    poliza: ClaimPolicyResponse
    siniestros_count: int
    oem_parts_count: int
    oem_catalog_ready: bool
    onboarding_photos_count: int = 0
    fotos_inspeccion_previa: list[OnboardingPhotoResponse] = Field(default_factory=list)
    created_at: datetime


class OnboardingPhotoListResponse(BaseModel):
    """Listado de fotografías de inspección previa asociadas a un vehículo."""

    model_config = ConfigDict(extra="forbid")

    vehiculo_id: UUID
    items: list[OnboardingPhotoResponse]
    total: int


class OnboardingPhotoUploadResponse(BaseModel):
    """Resultado de ingesta forense y almacenamiento WebP de fotos de inspección previa."""

    model_config = ConfigDict(extra="forbid")

    vehiculo_id: UUID
    uploaded_count: int
    fotos: list[OnboardingPhotoResponse]


class VehicleListResponse(BaseModel):
    """Listado de vehículos asegurados del tenant autenticado."""

    model_config = ConfigDict(extra="forbid")

    items: list[VehicleSummaryResponse]
    total: int
