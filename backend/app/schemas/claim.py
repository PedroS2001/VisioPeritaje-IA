"""Esquemas Pydantic v2 para siniestros, alta de expedientes, detalle e ingesta forense."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import (
    AnguloFoto,
    FranquiciaTipo,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    PolizaEstado,
    SiniestroEstado,
    TechnicalAction,
    UserRole,
    VlmModelTier,
)

_QUANT_2 = Decimal("0.01")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_AR_THOUSANDS_DOT_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_US_THOUSANDS_COMMA_RE = re.compile(r"^\d{1,3}(?:,\d{3})+$")


def _quantize_money(value: Decimal) -> Decimal:
    """Cuantiza importes, horas y paños a 2 decimales con ROUND_HALF_UP."""
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _ensure_utc(value: datetime) -> datetime:
    """Normaliza datetimes naive o con offset explícito hacia UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class BudgetItemCreateRequest(BaseModel):
    """Ítem individual del presupuesto cotizado por el taller al crear un siniestro."""

    model_config = ConfigDict(extra="forbid")

    codigo_pieza: PieceCode
    descripcion_taller: str = Field(min_length=2, max_length=240)
    accion_cotizada: TechnicalAction
    horas_chapa_cotizadas: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    panos_pintura_cotizados: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    costo_repuesto_cotizado: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    costo_mano_obra_cotizado: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    subtotal_item_cotizado: Decimal = Field(ge=Decimal("0.00"))

    @field_validator("descripcion_taller")
    @classmethod
    def _clean_description(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("La descripción del ítem debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator(
        "horas_chapa_cotizadas",
        "panos_pintura_cotizados",
        "costo_repuesto_cotizado",
        "costo_mano_obra_cotizado",
        "subtotal_item_cotizado",
    )
    @classmethod
    def _quantize_amounts(cls, value: Decimal) -> Decimal:
        return _quantize_money(value)


class ClaimBudgetCreateRequest(BaseModel):
    """Presupuesto inicial opcional presentado por el taller para el siniestro."""

    model_config = ConfigDict(extra="forbid")

    taller_nombre: str = Field(min_length=2, max_length=160)
    taller_cuit: str | None = Field(default=None, max_length=32)
    numero_presupuesto: str = Field(min_length=2, max_length=64)
    moneda: str = Field(default="ARS", min_length=3, max_length=3)
    observaciones_taller: str | None = Field(default=None, max_length=2000)
    items: list[BudgetItemCreateRequest] = Field(min_length=1, max_length=50)

    @field_validator("taller_nombre", "numero_presupuesto")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("El campo debe contener al menos 2 caracteres visibles.")
        return cleaned

    @field_validator("moneda")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("La moneda debe ser un código ISO-4217 de 3 letras (p. ej. ARS).")
        return cleaned


class ClaimCreateRequest(BaseModel):
    """Solicitud de alta de expediente de siniestro vinculada a vehículo y póliza vigente."""

    model_config = ConfigDict(extra="forbid")

    vehiculo_id: UUID | None = None
    patente: str | None = Field(default=None, max_length=24)
    numero_siniestro: str | None = Field(default=None, max_length=64)
    fecha_ocurrencia: datetime
    fecha_denuncia: datetime | None = None
    relato_denuncia: str = Field(min_length=5, max_length=4000)
    ubicacion_lat: Decimal | None = Field(default=None, ge=Decimal("-90"), le=Decimal("90"))
    ubicacion_lon: Decimal | None = Field(default=None, ge=Decimal("-180"), le=Decimal("180"))
    reserva_economica_acid: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    presupuesto_taller: ClaimBudgetCreateRequest | None = None

    @field_validator("patente")
    @classmethod
    def _normalize_patente(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None

    @field_validator("numero_siniestro")
    @classmethod
    def _normalize_numero_siniestro(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("relato_denuncia")
    @classmethod
    def _clean_relato(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("El relato de denuncia debe tener al menos 5 caracteres.")
        return cleaned

    @field_validator("fecha_ocurrencia", "fecha_denuncia")
    @classmethod
    def _normalize_dates(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return _ensure_utc(value)

    @field_validator("reserva_economica_acid")
    @classmethod
    def _quantize_reserva(cls, value: Decimal) -> Decimal:
        return _quantize_money(value)

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> ClaimCreateRequest:
        if self.vehiculo_id is None and self.patente is None:
            raise ValueError("Debe indicar 'vehiculo_id' o 'patente' para identificar el vehículo.")
        if (self.ubicacion_lat is None) != (self.ubicacion_lon is None):
            raise ValueError("Debe enviar 'ubicacion_lat' y 'ubicacion_lon' juntos o omitir ambos.")
        if self.fecha_denuncia is not None and self.fecha_ocurrencia > self.fecha_denuncia:
            raise ValueError("'fecha_ocurrencia' no puede ser posterior a 'fecha_denuncia'.")
        return self


class ClaimSummaryResponse(BaseModel):
    """Resumen de siniestro para bandeja SLA y verificación de API."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    numero_siniestro: str
    estado: SiniestroEstado
    fecha_ocurrencia: datetime
    fecha_denuncia: datetime
    sla_vencimiento_art56: datetime
    sla_dias_restantes: int
    patente: str
    vehiculo_descripcion: str
    numero_poliza: str
    suma_asegurada: Decimal
    valor_franquicia: Decimal
    reserva_economica_acid: Decimal
    total_presupuestado: Decimal | None = None
    total_baremo_cesvi: Decimal | None = None
    monto_a_indemnizar_neto: Decimal | None = None
    flag_sospecha_fraude: bool
    flag_destruccion_total: bool
    flag_alerta_exif: bool
    twin_claim_id: UUID | None = None
    creado_por_nombre: str | None = None
    creado_por_rol: UserRole | None = None
    taller_codigo: str | None = None
    taller_origen_nombre: str | None = None


class ClaimListResponse(BaseModel):
    """Contenedor paginable de listado de siniestros."""

    model_config = ConfigDict(extra="forbid")

    items: list[ClaimSummaryResponse]
    total: int


class WorkshopOptionResponse(BaseModel):
    """Taller homologado activo disponible para asignar o cargar presupuestos."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    nombre_completo: str
    taller_codigo: str | None = None


class WorkshopListResponse(BaseModel):
    """Lista de talleres homologados activos dentro del tenant."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkshopOptionResponse]
    total: int


class ClaimPolicyResponse(BaseModel):
    """Datos contractuales de la póliza vinculada al siniestro."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    numero_poliza: str
    asegurado_nombre: str
    estado: PolizaEstado
    cobertura_tipo: str
    suma_asegurada: Decimal
    tipo_franquicia: FranquiciaTipo
    valor_franquicia: Decimal
    vigencia_desde: datetime
    vigencia_hasta: datetime


class ClaimVehicleResponse(BaseModel):
    """Datos identificatorios del vehículo asegurado."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    vin: str
    patente: str
    marca: str
    modelo: str
    version: str | None = None
    anio: int
    color: str | None = None


class OnboardingPhotoResponse(BaseModel):
    """Fotografía previa de alta de póliza para cotejo de preexistencias."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    vehiculo_id: UUID
    angulo: AnguloFoto
    image_url: str
    storage_key_webp: str
    sha256_hash: str
    observaciones_alta: str | None = None
    danos_preexistentes_json: list[dict[str, Any]]
    tomada_en: datetime


class ClaimPhotoResponse(BaseModel):
    """Evidencia fotográfica validada por CPU forense y asociada al siniestro."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    angulo: AnguloFoto
    image_url: str
    mime_type: str
    tamano_bytes_raw: int
    tamano_bytes_webp: int
    sha256_raw: str
    server_timestamp_utc: datetime
    varianza_laplaciano: Decimal
    brillo_medio: Decimal
    ela_score: Decimal | None = None
    validacion_forense_ok: bool
    alerta_exif: bool
    alerta_ela: bool
    exif_fecha_captura: datetime | None = None
    exif_lat: Decimal | None = None
    exif_lon: Decimal | None = None
    exif_metadata_json: dict[str, Any]
    pii_rostros_difuminados: int
    has_embedding: bool


class ClaimBudgetItemResponse(BaseModel):
    """Ítem del presupuesto presentado por el taller."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    codigo_pieza: PieceCode
    descripcion_taller: str
    accion_cotizada: TechnicalAction
    horas_chapa_cotizadas: Decimal
    panos_pintura_cotizados: Decimal
    costo_repuesto_cotizado: Decimal
    costo_mano_obra_cotizado: Decimal
    subtotal_item_cotizado: Decimal


class ClaimBudgetResponse(BaseModel):
    """Presupuesto completo del taller con desglose de ítems."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    taller_nombre: str
    taller_cuit: str | None = None
    numero_presupuesto: str
    moneda: str
    total_presupuestado: Decimal
    observaciones_taller: str | None = None
    created_at: datetime
    items: list[ClaimBudgetItemResponse]


class ClaimAiDetectionResponse(BaseModel):
    """Detección física perceptual del VLM (estrictamente sin campos monetarios)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    foto_siniestro_id: UUID | None = None
    codigo_pieza: PieceCode
    display_name: str
    severidad_fisica: PhysicalSeverity
    accion_tecnica_prescrita: TechnicalAction
    requiere_reemplazo: bool
    bounding_box_normalized: list[float]
    presente_en_inspeccion_previa: bool
    confianza_perceptual: Decimal | None = None
    notas_fisicas: str | None = None


class ClaimAiAssessmentSummaryResponse(BaseModel):
    """Resumen del dictamen perceptual IA y su telemetría FinOps/antifraude."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    vlm_backend: str
    vlm_model_tier: VlmModelTier
    vlm_model_name: str
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    telemetry_estimated_cost_usd: Decimal
    max_cosine_similarity: Decimal
    duplicate_detected: bool
    twin_claim_id: UUID | None = None
    created_at: datetime
    detecciones: list[ClaimAiDetectionResponse]


class ClaimSettlementSummaryResponse(BaseModel):
    """Resumen de la liquidación oficial determinística ACID."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    dictamen_ia_id: UUID | None = None
    presupuesto_taller_id: UUID | None = None
    estado: LiquidacionEstado
    total_presupuesto_taller: Decimal
    total_baremo_cesvi: Decimal
    ahorro_sobreprecio_detectado: Decimal
    monto_franquicia_aplicada: Decimal
    monto_a_indemnizar_neto: Decimal
    suma_asegurada_referencia: Decimal
    ratio_destruccion_total_pct: Decimal
    es_destruccion_total: bool
    bloqueada_por_fraude: bool
    desglose_auditoria_json: list[dict[str, Any]]
    aprobado_por_user_id: UUID | None = None
    aprobado_en: datetime | None = None


class ClaimDetailResponse(BaseModel):
    """Vista integral de un expediente de siniestro para consola y captura móvil."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    numero_siniestro: str
    estado: SiniestroEstado
    creado_por_user_id: UUID | None = None
    creado_por_nombre: str | None = None
    creado_por_rol: UserRole | None = None
    taller_codigo: str | None = None
    taller_origen_nombre: str | None = None
    fecha_ocurrencia: datetime
    fecha_denuncia: datetime
    sla_vencimiento_art56: datetime
    sla_dias_restantes: int
    relato_denuncia: str
    ubicacion_lat: Decimal | None = None
    ubicacion_lon: Decimal | None = None
    reserva_economica_acid: Decimal
    flag_sospecha_fraude: bool
    fraude_desestimado: bool = False
    flag_destruccion_total: bool
    flag_alerta_exif: bool
    flag_requiere_fosa_mecanica: bool
    twin_claim_id: UUID | None = None
    vehiculo: ClaimVehicleResponse
    poliza: ClaimPolicyResponse
    fotos_inspeccion_previa: list[OnboardingPhotoResponse]
    fotos: list[ClaimPhotoResponse]
    presupuestos: list[ClaimBudgetResponse]
    dictamenes_ia: list[ClaimAiAssessmentSummaryResponse]
    liquidacion_oficial: ClaimSettlementSummaryResponse | None = None


class EvidenceUploadPackResponse(BaseModel):
    """Respuesta HTTP 202 tras superar la barrera forense CPU y encolar evidencia."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    claim_id: UUID
    estado_siniestro: SiniestroEstado
    queue_status: Literal["QUEUED", "DEGRADED_INLINE"]
    uploaded_count: int
    alerta_exif_detectada: bool
    alerta_ela_detectada: bool
    fotos: list[ClaimPhotoResponse]


class ParsedBudgetDraftItem(BaseModel):
    """Ítem de presupuesto extraído vía OCR/SLM antes de confirmación humana."""

    model_config = ConfigDict(extra="forbid")

    codigo_pieza: PieceCode
    descripcion_taller: str = Field(min_length=2, max_length=240)
    accion_cotizada: TechnicalAction
    horas_chapa_cotizadas: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("999999999999.99"),
        allow_inf_nan=False,
    )
    panos_pintura_cotizados: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("999999999999.99"),
        allow_inf_nan=False,
    )
    costo_repuesto_cotizado: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("999999999999.99"),
        allow_inf_nan=False,
    )
    costo_mano_obra_cotizado: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("999999999999.99"),
        allow_inf_nan=False,
    )
    subtotal_item_cotizado: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("999999999999.99"),
        allow_inf_nan=False,
    )

    @field_validator("descripcion_taller", mode="before")
    @classmethod
    def _clean_description_before(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        cleaned = _CONTROL_CHARS_RE.sub("", value).strip()
        return cleaned[:240]

    @field_validator("descripcion_taller")
    @classmethod
    def _clean_description(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("La descripción del ítem debe tener al menos 2 caracteres.")
        return cleaned[:240]

    @field_validator(
        "horas_chapa_cotizadas",
        "panos_pintura_cotizados",
        "costo_repuesto_cotizado",
        "costo_mano_obra_cotizado",
        "subtotal_item_cotizado",
        mode="before",
    )
    @classmethod
    def _coerce_decimal_before(cls, value: Any) -> Any:
        if value is None:
            return Decimal("0.00")
        if isinstance(value, str):
            cleaned = value.strip().replace("$", "").replace(" ", "")
            if not cleaned:
                return Decimal("0.00")
            if "," in cleaned and "." in cleaned:
                if cleaned.rfind(",") > cleaned.rfind("."):
                    cleaned = cleaned.replace(".", "").replace(",", ".")
                else:
                    cleaned = cleaned.replace(",", "")
            elif "," in cleaned:
                if _US_THOUSANDS_COMMA_RE.fullmatch(cleaned):
                    cleaned = cleaned.replace(",", "")
                else:
                    cleaned = cleaned.replace(",", ".")
            elif "." in cleaned and _AR_THOUSANDS_DOT_RE.fullmatch(cleaned):
                cleaned = cleaned.replace(".", "")
            try:
                return Decimal(cleaned)
            except InvalidOperation as exc:
                raise ValueError(f"Monto o cantidad decimal inválida: {value}") from exc
        return value

    @field_validator(
        "horas_chapa_cotizadas",
        "panos_pintura_cotizados",
        "costo_repuesto_cotizado",
        "costo_mano_obra_cotizado",
        "subtotal_item_cotizado",
    )
    @classmethod
    def _quantize_amounts(cls, value: Decimal) -> Decimal:
        return _quantize_money(value)

    @model_validator(mode="after")
    def _ensure_subtotal(self) -> ParsedBudgetDraftItem:
        if self.subtotal_item_cotizado == Decimal("0.00"):
            component_sum = self.costo_repuesto_cotizado + self.costo_mano_obra_cotizado
            if component_sum > Decimal("0.00"):
                self.subtotal_item_cotizado = _quantize_money(component_sum)
        elif (
            self.subtotal_item_cotizado > Decimal("0.00")
            and self.costo_repuesto_cotizado == Decimal("0.00")
            and self.costo_mano_obra_cotizado == Decimal("0.00")
        ):
            if self.accion_cotizada == TechnicalAction.REEMPLAZAR:
                self.costo_repuesto_cotizado = self.subtotal_item_cotizado
            else:
                self.costo_mano_obra_cotizado = self.subtotal_item_cotizado
        return self


class ParsedBudgetDraftResponse(BaseModel):
    """Borrador estructurado de presupuesto extraído de PDF/foto con defensa LLM01."""

    model_config = ConfigDict(extra="forbid")

    taller_nombre: str = Field(min_length=2, max_length=160)
    taller_cuit: str | None = Field(default=None, max_length=32)
    numero_presupuesto: str = Field(min_length=2, max_length=64)
    moneda: str = Field(default="ARS", min_length=3, max_length=3)
    observaciones_taller: str | None = Field(default=None, max_length=2000)
    items: list[ParsedBudgetDraftItem] = Field(min_length=1, max_length=50)
    total_presupuestado: Decimal = Field(
        ge=Decimal("0.00"),
        le=Decimal("999999999999.99"),
        allow_inf_nan=False,
    )
    source_filename: str
    source_mime_type: str
    llm_backend: str
    model_name: str
    latency_ms: int = Field(ge=0)
    prompt_injection_detected: bool
    detected_injection_patterns: list[str] = Field(default_factory=list)
    pii_masked: bool
    requires_human_confirmation: bool = True
    warnings: list[str] = Field(default_factory=list)

    @field_validator("total_presupuestado")
    @classmethod
    def _quantize_total(cls, value: Decimal) -> Decimal:
        return _quantize_money(value)
