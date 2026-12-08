"""Esquemas Pydantic v2 para listado resumido de siniestros."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.enums import SiniestroEstado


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


class ClaimListResponse(BaseModel):
    """Contenedor paginable de listado de siniestros."""

    model_config = ConfigDict(extra="forbid")

    items: list[ClaimSummaryResponse]
    total: int
