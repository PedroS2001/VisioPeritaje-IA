"""Motor determinístico puro de liquidación CESVI, OEM por VIN, franquicia, DT 80% y SLA Art. 56."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from fastapi import status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.logging import mask_pii
from app.models.ai_assessment import DictamenPericialIA
from app.models.catalog import BaremoCesvi, CatalogoRepuestosVin
from app.models.claim import PresupuestoTaller, Siniestro
from app.models.enums import (
    FranquiciaTipo,
    ItemAuditStatus,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    PolizaEstado,
    SiniestroEstado,
    TechnicalAction,
    UserRole,
)
from app.models.identity import User
from app.models.policy import Poliza, Vehiculo
from app.models.settlement import AuditLog, LiquidacionOficial
from app.schemas.settlement import (
    FraudClearRequest,
    FraudRejectRequest,
    SettlementAdjustRequest,
    SettlementAuditLineItem,
    SettlementCalculateRequest,
    SettlementItemAdjustmentInput,
    SettlementResponse,
    SettlementSignOffRequest,
    SignOffDecision,
    SlaArt56StatusResponse,
    SlaSemaphoreStatus,
)
from app.schemas.vision import PIECE_DISPLAY_NAMES

ZERO_ARS = Decimal("0.00")
_QUANT_2 = Decimal("0.01")
HUNDRED = Decimal("100.00")
TOTAL_LOSS_THRESHOLD_PCT = Decimal("80.00")
DEFAULT_FRAUD_COSINE_THRESHOLD = Decimal("0.88")
SLA_ART56_DAYS = 30

_SEVERITY_RANK: dict[PhysicalSeverity, int] = {
    PhysicalSeverity.RAYON_SUPERFICIAL: 1,
    PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE: 2,
    PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL: 3,
    PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA: 4,
}

_ACTION_RANK: dict[TechnicalAction, int] = {
    TechnicalAction.SIN_DANO_NO_INTERVENIR: 0,
    TechnicalAction.PULIR_Y_ABRILLANTAR: 1,
    TechnicalAction.REPARAR_Y_PINTAR: 2,
    TechnicalAction.REEMPLAZAR: 3,
}


class SettlementError(Exception):
    """Excepción base del motor determinístico de liquidación."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "SETTLEMENT_ERROR",
        http_status: int = status.HTTP_422_UNPROCESSABLE_CONTENT,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


class SettlementNotFoundError(SettlementError):
    """Recurso de siniestro o liquidación inexistente dentro del tenant."""

    def __init__(self, message: str, *, code: str = "SETTLEMENT_NOT_FOUND") -> None:
        super().__init__(message, code=code, http_status=status.HTTP_404_NOT_FOUND)


class SettlementValidationError(SettlementError):
    """Falta catálogo, póliza no vigente o datos incompatibles para liquidar."""

    def __init__(self, message: str, *, code: str = "SETTLEMENT_VALIDATION_ERROR") -> None:
        super().__init__(
            message,
            code=code,
            http_status=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )


class SettlementConflictError(SettlementError):
    """Transición inválida de estado, doble liquidación o bloqueo antifraude/DT."""

    def __init__(self, message: str, *, code: str = "SETTLEMENT_CONFLICT") -> None:
        super().__init__(message, code=code, http_status=status.HTTP_409_CONFLICT)


class SettlementForbiddenError(SettlementError):
    """Acción restringida a un rol superior (p. ej. Gerencia Antifraude)."""

    def __init__(self, message: str, *, code: str = "SETTLEMENT_FORBIDDEN") -> None:
        super().__init__(message, code=code, http_status=status.HTTP_403_FORBIDDEN)


@dataclass(frozen=True, slots=True)
class BaremoRuleInput:
    """Regla tabulada oficial del baremo CESVI en aritmética decimal exacta."""

    codigo_pieza: PieceCode
    severidad_dano: PhysicalSeverity
    accion_oficial: TechnicalAction
    horas_chapa_baremo: Decimal
    panos_pintura_baremo: Decimal
    tarifa_hora_chapa_ars: Decimal
    tarifa_pano_pintura_ars: Decimal


@dataclass(frozen=True, slots=True)
class VinPartInput:
    """Precio oficial de repuesto OEM indexado por prefijo VIN y pieza."""

    codigo_pieza: PieceCode
    numero_parte_oem: str
    descripcion_oem: str
    precio_lista_oem_ars: Decimal


@dataclass(frozen=True, slots=True)
class PolicyTermsInput:
    """Condiciones económicas de la póliza necesarias para liquidar."""

    suma_asegurada: Decimal
    tipo_franquicia: FranquiciaTipo
    valor_franquicia: Decimal


@dataclass(frozen=True, slots=True)
class DetectionInput:
    """Detección física perceptual proveniente del dictamen IA (sin montos)."""

    codigo_pieza: PieceCode
    severidad_fisica: PhysicalSeverity
    accion_tecnica_prescrita: TechnicalAction
    requiere_reemplazo: bool
    presente_en_inspeccion_previa: bool = False
    display_name: str | None = None


@dataclass(frozen=True, slots=True)
class BudgetItemInput:
    """Ítem cotizado por el taller chapista para una pieza."""

    codigo_pieza: PieceCode
    descripcion_taller: str
    accion_cotizada: TechnicalAction
    horas_chapa_cotizadas: Decimal
    panos_pintura_cotizados: Decimal
    costo_repuesto_cotizado: Decimal
    costo_mano_obra_cotizado: Decimal
    subtotal_item_cotizado: Decimal


@dataclass(frozen=True, slots=True)
class SettlementComputationInput:
    """Entrada pura y autocontenida del motor determinístico de liquidación."""

    policy: PolicyTermsInput
    detections: Sequence[DetectionInput]
    budget_items: Sequence[BudgetItemInput]
    baremo_by_key: Mapping[tuple[PieceCode, PhysicalSeverity], BaremoRuleInput]
    vin_parts_by_piece: Mapping[PieceCode, VinPartInput]
    preexisting_piece_codes: frozenset[PieceCode] = field(default_factory=frozenset)
    flag_sospecha_fraude: bool = False
    fraud_cleared_by_manager: bool = False
    max_cosine_similarity: Decimal = Decimal("0.0000")
    fraud_cosine_threshold: Decimal = DEFAULT_FRAUD_COSINE_THRESHOLD
    twin_claim_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class SettlementComputationResult:
    """Resultado determinístico completo listo para persistencia ACID."""

    estado_liquidacion: LiquidacionEstado
    estado_siniestro: SiniestroEstado
    total_presupuesto_taller: Decimal
    total_baremo_cesvi: Decimal
    ahorro_sobreprecio_detectado: Decimal
    monto_franquicia_aplicada: Decimal
    monto_a_indemnizar_neto: Decimal
    suma_asegurada_referencia: Decimal
    ratio_destruccion_total_pct: Decimal
    es_destruccion_total: bool
    bloqueada_por_fraude: bool
    desglose_auditoria: tuple[SettlementAuditLineItem, ...]


def quantize_money(value: Decimal) -> Decimal:
    """Cuantiza cualquier importe, hora, paño o porcentaje a 2 decimales con ROUND_HALF_UP."""
    if not isinstance(value, Decimal):
        raise SettlementValidationError(
            "Todos los valores financieros deben representarse como Decimal exacto."
        )
    if not value.is_finite():
        raise SettlementValidationError("Se detectó un valor numérico no finito en liquidación.")
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def evaluate_sla_art56(
    fecha_denuncia: datetime,
    sla_vencimiento_art56: datetime,
    *,
    now: datetime | None = None,
) -> SlaArt56StatusResponse:
    """Calcula el semáforo del plazo legal de 30 días (Art. 56 Ley 17.418)."""
    reference_now = now or datetime.now(UTC)
    if reference_now.tzinfo is None:
        reference_now = reference_now.replace(tzinfo=UTC)
    vencimiento_utc = (
        sla_vencimiento_art56.replace(tzinfo=UTC)
        if sla_vencimiento_art56.tzinfo is None
        else sla_vencimiento_art56.astimezone(UTC)
    )
    denuncia_utc = (
        fecha_denuncia.replace(tzinfo=UTC)
        if fecha_denuncia.tzinfo is None
        else fecha_denuncia.astimezone(UTC)
    )

    dias_restantes = (vencimiento_utc - reference_now).days
    if dias_restantes < 0:
        semaforo = SlaSemaphoreStatus.VENCIDO
    elif dias_restantes <= 3:
        semaforo = SlaSemaphoreStatus.ROJO
    elif dias_restantes <= 10:
        semaforo = SlaSemaphoreStatus.AMARILLO
    else:
        semaforo = SlaSemaphoreStatus.VERDE

    return SlaArt56StatusResponse(
        fecha_denuncia=denuncia_utc,
        sla_vencimiento_art56=vencimiento_utc,
        dias_restantes=dias_restantes,
        plazo_legal_dias=SLA_ART56_DAYS,
        semaforo=semaforo,
        vencido=dias_restantes < 0,
    )


def compute_deductible(policy: PolicyTermsInput, total_baremo_cesvi: Decimal) -> Decimal:
    """Calcula la franquicia contractual en Decimal según modalidad fija o porcentual."""
    baremo = quantize_money(max(ZERO_ARS, total_baremo_cesvi))
    suma = quantize_money(policy.suma_asegurada)
    valor = quantize_money(max(ZERO_ARS, policy.valor_franquicia))

    if policy.tipo_franquicia == FranquiciaTipo.FIJA:
        return valor
    if policy.tipo_franquicia == FranquiciaTipo.PORCENTUAL_SUMA:
        return quantize_money((suma * valor) / HUNDRED)
    if policy.tipo_franquicia == FranquiciaTipo.PORCENTUAL_DANO:
        return quantize_money((baremo * valor) / HUNDRED)

    raise SettlementValidationError(
        f"Tipo de franquicia no soportado: '{policy.tipo_franquicia}'."
    )


def compute_total_loss_ratio(
    total_baremo_cesvi: Decimal,
    suma_asegurada: Decimal,
) -> tuple[Decimal, bool]:
    """Evalúa la cláusula de Destrucción Total (>= 80.00% de la suma asegurada)."""
    if suma_asegurada <= ZERO_ARS:
        raise SettlementValidationError("La suma asegurada debe ser estrictamente positiva.")
    baremo = quantize_money(max(ZERO_ARS, total_baremo_cesvi))
    raw_ratio = (baremo * HUNDRED) / suma_asegurada
    is_total_loss = raw_ratio >= TOTAL_LOSS_THRESHOLD_PCT
    display_ratio = quantize_money(raw_ratio)
    if not is_total_loss and display_ratio >= TOTAL_LOSS_THRESHOLD_PCT:
        display_ratio = Decimal("79.99")
    return display_ratio, is_total_loss


def _consolidate_detections(
    detections: Sequence[DetectionInput],
    preexisting_piece_codes: frozenset[PieceCode],
) -> dict[PieceCode, DetectionInput]:
    """Agrupa detecciones por pieza quedándose con la mayor severidad y marcas de preexistencia."""
    grouped: dict[PieceCode, list[DetectionInput]] = {}
    for det in detections:
        grouped.setdefault(det.codigo_pieza, []).append(det)

    consolidated: dict[PieceCode, DetectionInput] = {}
    for piece, items in grouped.items():
        active = [
            item
            for item in items
            if item.accion_tecnica_prescrita != TechnicalAction.SIN_DANO_NO_INTERVENIR
        ]
        pool = active or items
        primary = max(pool, key=lambda item: _SEVERITY_RANK[item.severidad_fisica])
        preexisting = (piece in preexisting_piece_codes) or any(
            item.presente_en_inspeccion_previa for item in items
        )
        requires_replacement = any(item.requiere_reemplazo for item in pool)
        consolidated[piece] = DetectionInput(
            codigo_pieza=piece,
            severidad_fisica=primary.severidad_fisica,
            accion_tecnica_prescrita=primary.accion_tecnica_prescrita,
            requiere_reemplazo=requires_replacement,
            presente_en_inspeccion_previa=preexisting,
            display_name=primary.display_name or PIECE_DISPLAY_NAMES.get(piece, piece.value),
        )
    return consolidated


def _consolidate_budget_items(
    budget_items: Sequence[BudgetItemInput],
) -> dict[PieceCode, BudgetItemInput]:
    """Agrupa renglones del taller por pieza preservando orden y evitando doble pago por baremo."""
    grouped: dict[PieceCode, BudgetItemInput] = {}
    for item in budget_items:
        existing = grouped.get(item.codigo_pieza)
        if existing is None:
            grouped[item.codigo_pieza] = BudgetItemInput(
                codigo_pieza=item.codigo_pieza,
                descripcion_taller=item.descripcion_taller,
                accion_cotizada=item.accion_cotizada,
                horas_chapa_cotizadas=quantize_money(item.horas_chapa_cotizadas),
                panos_pintura_cotizados=quantize_money(item.panos_pintura_cotizados),
                costo_repuesto_cotizado=quantize_money(item.costo_repuesto_cotizado),
                costo_mano_obra_cotizado=quantize_money(item.costo_mano_obra_cotizado),
                subtotal_item_cotizado=quantize_money(item.subtotal_item_cotizado),
            )
            continue

        chosen_action = (
            item.accion_cotizada
            if _ACTION_RANK[item.accion_cotizada] > _ACTION_RANK[existing.accion_cotizada]
            else existing.accion_cotizada
        )
        grouped[item.codigo_pieza] = BudgetItemInput(
            codigo_pieza=item.codigo_pieza,
            descripcion_taller=f"{existing.descripcion_taller} + {item.descripcion_taller}"[:240],
            accion_cotizada=chosen_action,
            horas_chapa_cotizadas=quantize_money(
                existing.horas_chapa_cotizadas + item.horas_chapa_cotizadas
            ),
            panos_pintura_cotizados=quantize_money(
                existing.panos_pintura_cotizados + item.panos_pintura_cotizados
            ),
            costo_repuesto_cotizado=quantize_money(
                existing.costo_repuesto_cotizado + item.costo_repuesto_cotizado
            ),
            costo_mano_obra_cotizado=quantize_money(
                existing.costo_mano_obra_cotizado + item.costo_mano_obra_cotizado
            ),
            subtotal_item_cotizado=quantize_money(
                existing.subtotal_item_cotizado + item.subtotal_item_cotizado
            ),
        )
    return grouped


def _classify_item_status(
    *,
    budget_item: BudgetItemInput | None,
    baremo_rule: BaremoRuleInput,
    horas_baremo: Decimal,
    panos_baremo: Decimal,
    costo_repuesto_oem: Decimal,
    homologado_ars: Decimal,
) -> tuple[ItemAuditStatus, str]:
    """Clasifica el desvío determinístico entre presupuesto de taller y baremo oficial."""
    if budget_item is None:
        return (
            ItemAuditStatus.APROBADO_BAREMO,
            "Pieza dañada detectada por IA incorporada automáticamente por baremo CESVI.",
        )

    reasons: list[str] = []
    if budget_item.accion_cotizada != baremo_rule.accion_oficial:
        reasons.append(
            f"acción cotizada {budget_item.accion_cotizada.value} vs. oficial "
            f"{baremo_rule.accion_oficial.value}"
        )
    if budget_item.horas_chapa_cotizadas > horas_baremo:
        reasons.append(
            f"horas chapa {budget_item.horas_chapa_cotizadas} vs. baremo {horas_baremo}"
        )
    if budget_item.costo_repuesto_cotizado > costo_repuesto_oem:
        reasons.append(
            f"repuesto ARS {budget_item.costo_repuesto_cotizado} vs. OEM ARS {costo_repuesto_oem}"
        )
    if budget_item.panos_pintura_cotizados > panos_baremo:
        reasons.append(
            f"paños pintura {budget_item.panos_pintura_cotizados} vs. baremo {panos_baremo}"
        )

    if (
        budget_item.accion_cotizada != baremo_rule.accion_oficial
        or budget_item.horas_chapa_cotizadas > horas_baremo
        or budget_item.costo_repuesto_cotizado > costo_repuesto_oem
    ):
        return (
            ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO,
            "Objeción automática por baremo CESVI/VIN: " + "; ".join(reasons) + ".",
        )

    if budget_item.panos_pintura_cotizados > panos_baremo:
        return (
            ItemAuditStatus.AJUSTADO_PANOS,
            "Ajustado por baremo de pintura: " + "; ".join(reasons) + ".",
        )

    if budget_item.subtotal_item_cotizado > homologado_ars:
        return (
            ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO,
            (
                "Objeción automática por tarifa: cotizado ARS "
                f"{budget_item.subtotal_item_cotizado} supera homologado ARS {homologado_ars}."
            ),
        )

    return (
        ItemAuditStatus.APROBADO_BAREMO,
        "Cotización alineada con baremo CESVI y catálogo OEM por VIN.",
    )


def compute_deterministic_settlement(
    inp: SettlementComputationInput,
) -> SettlementComputationResult:
    """Ejecuta el cálculo completo CESVI/VIN/Franquicia/DT 80% exclusivamente en Decimal."""
    suma_asegurada = quantize_money(inp.policy.suma_asegurada)
    if suma_asegurada <= ZERO_ARS:
        raise SettlementValidationError("La suma asegurada de la póliza debe ser mayor a cero.")

    consolidated_detections = _consolidate_detections(
        inp.detections,
        inp.preexisting_piece_codes,
    )
    grouped_budget = _consolidate_budget_items(inp.budget_items)
    total_presupuesto = quantize_money(
        sum((item.subtotal_item_cotizado for item in grouped_budget.values()), ZERO_ARS)
    )

    ordered_pieces: list[PieceCode] = list(grouped_budget.keys())
    for piece, det in consolidated_detections.items():
        if piece not in grouped_budget and (
            det.accion_tecnica_prescrita != TechnicalAction.SIN_DANO_NO_INTERVENIR
        ):
            ordered_pieces.append(piece)

    fraud_blocked = (not inp.fraud_cleared_by_manager) and (
        inp.flag_sospecha_fraude or (inp.max_cosine_similarity >= inp.fraud_cosine_threshold)
    )
    if fraud_blocked:
        twin_note = (
            f" (siniestro gemelo {inp.twin_claim_id})" if inp.twin_claim_id is not None else ""
        )
        fraud_note = (
            f"EXC-03 Bloqueo Antifraude por similitud coseno pgvector = "
            f"{inp.max_cosine_similarity:.4f}{twin_note}."
        )
        fraud_lines: list[SettlementAuditLineItem] = []
        for piece in ordered_pieces:
            bud = grouped_budget.get(piece)
            det = consolidated_detections.get(piece)
            cotizado = bud.subtotal_item_cotizado if bud is not None else ZERO_ARS
            fraud_lines.append(
                SettlementAuditLineItem(
                    codigo_pieza=piece,
                    display_name=PIECE_DISPLAY_NAMES.get(piece, piece.value),
                    status=ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO,
                    accion_cotizada=bud.accion_cotizada if bud is not None else None,
                    accion_oficial=det.accion_tecnica_prescrita if det is not None else None,
                    severidad_fisica=det.severidad_fisica if det is not None else None,
                    horas_chapa_cotizadas=(
                        bud.horas_chapa_cotizadas if bud is not None else ZERO_ARS
                    ),
                    horas_chapa_baremo=ZERO_ARS,
                    panos_pintura_cotizados=(
                        bud.panos_pintura_cotizados if bud is not None else ZERO_ARS
                    ),
                    panos_pintura_baremo=ZERO_ARS,
                    costo_repuesto_cotizado=(
                        bud.costo_repuesto_cotizado if bud is not None else ZERO_ARS
                    ),
                    costo_repuesto_oem_ars=ZERO_ARS,
                    numero_parte_oem=None,
                    costo_mano_obra_baremo_ars=ZERO_ARS,
                    cotizado_ars=cotizado,
                    homologado_ars=ZERO_ARS,
                    desvio_ars=cotizado,
                    presente_en_inspeccion_previa=(
                        det.presente_en_inspeccion_previa if det is not None else False
                    ),
                    ajuste_manual_aplicado=False,
                    nota=fraud_note,
                )
            )
        return SettlementComputationResult(
            estado_liquidacion=LiquidacionEstado.BLOQUEADA_ANTIFRAUDE,
            estado_siniestro=SiniestroEstado.BLOQUEADO_ANTIFRAUDE,
            total_presupuesto_taller=total_presupuesto,
            total_baremo_cesvi=ZERO_ARS,
            ahorro_sobreprecio_detectado=total_presupuesto,
            monto_franquicia_aplicada=ZERO_ARS,
            monto_a_indemnizar_neto=ZERO_ARS,
            suma_asegurada_referencia=suma_asegurada,
            ratio_destruccion_total_pct=ZERO_ARS,
            es_destruccion_total=False,
            bloqueada_por_fraude=True,
            desglose_auditoria=tuple(fraud_lines),
        )

    lines: list[SettlementAuditLineItem] = []
    for piece in ordered_pieces:
        bud = grouped_budget.get(piece)
        det = consolidated_detections.get(piece)
        display_name = (
            det.display_name
            if det is not None and det.display_name
            else PIECE_DISPLAY_NAMES.get(piece, piece.value)
        )
        cotizado_ars = bud.subtotal_item_cotizado if bud is not None else ZERO_ARS
        horas_cot = bud.horas_chapa_cotizadas if bud is not None else ZERO_ARS
        panos_cot = bud.panos_pintura_cotizados if bud is not None else ZERO_ARS
        rep_cot = bud.costo_repuesto_cotizado if bud is not None else ZERO_ARS
        accion_cot = bud.accion_cotizada if bud is not None else None

        if det is None or det.accion_tecnica_prescrita == TechnicalAction.SIN_DANO_NO_INTERVENIR:
            lines.append(
                SettlementAuditLineItem(
                    codigo_pieza=piece,
                    display_name=display_name,
                    status=ItemAuditStatus.RECHAZADO_PIEZA_INTACTA,
                    accion_cotizada=accion_cot,
                    accion_oficial=TechnicalAction.SIN_DANO_NO_INTERVENIR,
                    severidad_fisica=det.severidad_fisica if det is not None else None,
                    horas_chapa_cotizadas=horas_cot,
                    horas_chapa_baremo=ZERO_ARS,
                    panos_pintura_cotizados=panos_cot,
                    panos_pintura_baremo=ZERO_ARS,
                    costo_repuesto_cotizado=rep_cot,
                    costo_repuesto_oem_ars=ZERO_ARS,
                    numero_parte_oem=None,
                    costo_mano_obra_baremo_ars=ZERO_ARS,
                    cotizado_ars=cotizado_ars,
                    homologado_ars=ZERO_ARS,
                    desvio_ars=cotizado_ars,
                    presente_en_inspeccion_previa=False,
                    ajuste_manual_aplicado=False,
                    nota="Pieza sin daño observable en evidencia fotográfica (pieza intacta).",
                )
            )
            continue

        if det.presente_en_inspeccion_previa or piece in inp.preexisting_piece_codes:
            lines.append(
                SettlementAuditLineItem(
                    codigo_pieza=piece,
                    display_name=display_name,
                    status=ItemAuditStatus.EXCLUIDO_PREEXISTENCIA,
                    accion_cotizada=accion_cot,
                    accion_oficial=det.accion_tecnica_prescrita,
                    severidad_fisica=det.severidad_fisica,
                    horas_chapa_cotizadas=horas_cot,
                    horas_chapa_baremo=ZERO_ARS,
                    panos_pintura_cotizados=panos_cot,
                    panos_pintura_baremo=ZERO_ARS,
                    costo_repuesto_cotizado=rep_cot,
                    costo_repuesto_oem_ars=ZERO_ARS,
                    numero_parte_oem=None,
                    costo_mano_obra_baremo_ars=ZERO_ARS,
                    cotizado_ars=cotizado_ars,
                    homologado_ars=ZERO_ARS,
                    desvio_ars=cotizado_ars,
                    presente_en_inspeccion_previa=True,
                    ajuste_manual_aplicado=False,
                    nota="Daño preexistente detectado en inspección previa de alta de póliza.",
                )
            )
            continue

        baremo_rule = inp.baremo_by_key.get((piece, det.severidad_fisica))
        if baremo_rule is None:
            raise SettlementValidationError(
                f"Falta regla en baremo_cesvi para pieza '{piece.value}' "
                f"y severidad '{det.severidad_fisica.value}'."
            )

        horas_baremo = quantize_money(baremo_rule.horas_chapa_baremo)
        panos_baremo = quantize_money(baremo_rule.panos_pintura_baremo)
        costo_mo_baremo = quantize_money(
            horas_baremo * quantize_money(baremo_rule.tarifa_hora_chapa_ars)
            + panos_baremo * quantize_money(baremo_rule.tarifa_pano_pintura_ars)
        )

        needs_oem_part = (
            baremo_rule.accion_oficial == TechnicalAction.REEMPLAZAR or det.requiere_reemplazo
        )
        if needs_oem_part:
            vin_part = inp.vin_parts_by_piece.get(piece)
            if vin_part is None:
                raise SettlementValidationError(
                    f"Falta precio OEM en catalogo_repuestos_vin para pieza '{piece.value}'."
                )
            costo_repuesto_oem = quantize_money(vin_part.precio_lista_oem_ars)
            numero_parte_oem: str | None = vin_part.numero_parte_oem
        else:
            costo_repuesto_oem = ZERO_ARS
            numero_parte_oem = None

        homologado_ars = quantize_money(costo_mo_baremo + costo_repuesto_oem)
        desvio_ars = quantize_money(cotizado_ars - homologado_ars)
        audit_status, nota = _classify_item_status(
            budget_item=bud,
            baremo_rule=baremo_rule,
            horas_baremo=horas_baremo,
            panos_baremo=panos_baremo,
            costo_repuesto_oem=costo_repuesto_oem,
            homologado_ars=homologado_ars,
        )

        lines.append(
            SettlementAuditLineItem(
                codigo_pieza=piece,
                display_name=display_name,
                status=audit_status,
                accion_cotizada=accion_cot,
                accion_oficial=baremo_rule.accion_oficial,
                severidad_fisica=det.severidad_fisica,
                horas_chapa_cotizadas=horas_cot,
                horas_chapa_baremo=horas_baremo,
                panos_pintura_cotizados=panos_cot,
                panos_pintura_baremo=panos_baremo,
                costo_repuesto_cotizado=rep_cot,
                costo_repuesto_oem_ars=costo_repuesto_oem,
                numero_parte_oem=numero_parte_oem,
                costo_mano_obra_baremo_ars=costo_mo_baremo,
                cotizado_ars=cotizado_ars,
                homologado_ars=homologado_ars,
                desvio_ars=desvio_ars,
                presente_en_inspeccion_previa=False,
                ajuste_manual_aplicado=False,
                nota=nota,
            )
        )

    return _finalize_totals(
        lines=lines,
        policy=inp.policy,
        total_presupuesto=total_presupuesto,
    )


def _finalize_totals(
    *,
    lines: Sequence[SettlementAuditLineItem],
    policy: PolicyTermsInput,
    total_presupuesto: Decimal,
) -> SettlementComputationResult:
    """Agrega totales, ahorro, Destrucción Total (>= 80%) y franquicia con piso cero."""
    suma_asegurada = quantize_money(policy.suma_asegurada)
    total_baremo = quantize_money(sum((line.homologado_ars for line in lines), ZERO_ARS))
    ahorro = max(ZERO_ARS, quantize_money(total_presupuesto - total_baremo))
    ratio_dt_pct, es_dt = compute_total_loss_ratio(total_baremo, suma_asegurada)

    if es_dt:
        franquicia_aplicada = ZERO_ARS
        neto = suma_asegurada
        estado_liq = LiquidacionEstado.DESTRUCCION_TOTAL
        estado_sin = SiniestroEstado.DESTRUCCION_TOTAL
    else:
        franquicia_aplicada = compute_deductible(policy, total_baremo)
        neto = max(ZERO_ARS, quantize_money(total_baremo - franquicia_aplicada))
        estado_liq = LiquidacionEstado.PENDIENTE_SIGN_OFF
        estado_sin = SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA

    return SettlementComputationResult(
        estado_liquidacion=estado_liq,
        estado_siniestro=estado_sin,
        total_presupuesto_taller=quantize_money(total_presupuesto),
        total_baremo_cesvi=total_baremo,
        ahorro_sobreprecio_detectado=ahorro,
        monto_franquicia_aplicada=franquicia_aplicada,
        monto_a_indemnizar_neto=neto,
        suma_asegurada_referencia=suma_asegurada,
        ratio_destruccion_total_pct=ratio_dt_pct,
        es_destruccion_total=es_dt,
        bloqueada_por_fraude=False,
        desglose_auditoria=tuple(lines),
    )


def apply_manual_adjustments(
    *,
    current_lines: Sequence[SettlementAuditLineItem],
    ajustes: Sequence[SettlementItemAdjustmentInput],
    policy: PolicyTermsInput,
    tarifa_hora_chapa_ars: Decimal,
    tarifa_pano_pintura_ars: Decimal,
    total_presupuesto_taller: Decimal,
    baremo_by_key: Mapping[tuple[PieceCode, PhysicalSeverity], BaremoRuleInput] | None = None,
) -> SettlementComputationResult:
    """Recalcula determinísticamente una liquidación tras ajustes manuales de un perito."""
    lines_by_piece: dict[PieceCode, SettlementAuditLineItem] = {
        line.codigo_pieza: line for line in current_lines
    }
    for adj in ajustes:
        if adj.codigo_pieza not in lines_by_piece:
            raise SettlementValidationError(
                f"La pieza '{adj.codigo_pieza.value}' no forma parte del desglose actual."
            )

    default_tarifa_hora = quantize_money(tarifa_hora_chapa_ars)
    default_tarifa_pano = quantize_money(tarifa_pano_pintura_ars)
    adj_by_piece = {adj.codigo_pieza: adj for adj in ajustes}

    updated_lines: list[SettlementAuditLineItem] = []
    for line in current_lines:
        adj = adj_by_piece.get(line.codigo_pieza)
        if adj is None:
            updated_lines.append(line)
            continue

        is_protected_exclusion = (
            line.status
            in {
                ItemAuditStatus.RECHAZADO_PIEZA_INTACTA,
                ItemAuditStatus.EXCLUIDO_PREEXISTENCIA,
            }
            or line.presente_en_inspeccion_previa
            or line.accion_oficial == TechnicalAction.SIN_DANO_NO_INTERVENIR
        )
        has_positive_override = any(
            val is not None and val > ZERO_ARS
            for val in (
                adj.horas_chapa_baremo,
                adj.panos_pintura_baremo,
                adj.costo_repuesto_oem_ars,
            )
        )
        if is_protected_exclusion and (not adj.excluir_item or has_positive_override):
            raise SettlementConflictError(
                f"La pieza '{line.codigo_pieza.value}' está en estado '{line.status.value}' "
                "y no puede habilitarse ni recibir montos mediante ajuste manual."
            )

        clean_nota = mask_pii(adj.nota_ajuste) if adj.nota_ajuste else None

        if adj.excluir_item:
            new_status = (
                line.status
                if line.status
                in {
                    ItemAuditStatus.RECHAZADO_PIEZA_INTACTA,
                    ItemAuditStatus.EXCLUIDO_PREEXISTENCIA,
                }
                else ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO
            )
            nota = clean_nota or "Ítem excluido manualmente por perito auditor."
            updated_lines.append(
                line.model_copy(
                    update={
                        "status": new_status,
                        "horas_chapa_baremo": ZERO_ARS,
                        "panos_pintura_baremo": ZERO_ARS,
                        "costo_repuesto_oem_ars": ZERO_ARS,
                        "costo_mano_obra_baremo_ars": ZERO_ARS,
                        "homologado_ars": ZERO_ARS,
                        "desvio_ars": quantize_money(line.cotizado_ars),
                        "ajuste_manual_aplicado": True,
                        "nota": nota,
                    }
                )
            )
            continue

        rule = (
            baremo_by_key.get((line.codigo_pieza, line.severidad_fisica))
            if baremo_by_key is not None and line.severidad_fisica is not None
            else None
        )
        tarifa_hora = (
            quantize_money(rule.tarifa_hora_chapa_ars)
            if rule is not None
            else default_tarifa_hora
        )
        tarifa_pano = (
            quantize_money(rule.tarifa_pano_pintura_ars)
            if rule is not None
            else default_tarifa_pano
        )

        horas = quantize_money(
            adj.horas_chapa_baremo
            if adj.horas_chapa_baremo is not None
            else line.horas_chapa_baremo
        )
        panos = quantize_money(
            adj.panos_pintura_baremo
            if adj.panos_pintura_baremo is not None
            else line.panos_pintura_baremo
        )
        repuesto = quantize_money(
            adj.costo_repuesto_oem_ars
            if adj.costo_repuesto_oem_ars is not None
            else line.costo_repuesto_oem_ars
        )
        costo_mo = quantize_money(horas * tarifa_hora + panos * tarifa_pano)
        homologado = quantize_money(costo_mo + repuesto)
        desvio = quantize_money(line.cotizado_ars - homologado)

        has_action_mismatch = (
            line.accion_cotizada is not None
            and line.accion_oficial is not None
            and line.accion_cotizada != line.accion_oficial
        )
        if (
            has_action_mismatch
            or line.horas_chapa_cotizadas > horas
            or line.costo_repuesto_cotizado > repuesto
        ):
            new_status = ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO
        elif line.panos_pintura_cotizados > panos:
            new_status = ItemAuditStatus.AJUSTADO_PANOS
        elif line.cotizado_ars > homologado:
            new_status = ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO
        else:
            new_status = ItemAuditStatus.APROBADO_BAREMO

        nota = clean_nota or f"Ajuste manual auditado ({horas}h chapa, {panos} paños)."
        updated_lines.append(
            line.model_copy(
                update={
                    "status": new_status,
                    "horas_chapa_baremo": horas,
                    "panos_pintura_baremo": panos,
                    "costo_repuesto_oem_ars": repuesto,
                    "costo_mano_obra_baremo_ars": costo_mo,
                    "homologado_ars": homologado,
                    "desvio_ars": desvio,
                    "ajuste_manual_aplicado": True,
                    "nota": nota,
                }
            )
        )

    return _finalize_totals(
        lines=updated_lines,
        policy=policy,
        total_presupuesto=total_presupuesto_taller,
    )


def build_erp_payload(
    *,
    liquidacion_id: UUID,
    siniestro_id: UUID,
    numero_siniestro: str,
    numero_poliza: str,
    vin: str,
    patente: str,
    decision: SignOffDecision,
    total_presupuesto_taller: Decimal,
    total_baremo_cesvi: Decimal,
    ahorro_sobreprecio_detectado: Decimal,
    monto_franquicia_aplicada: Decimal,
    monto_a_indemnizar_neto: Decimal,
    suma_asegurada_referencia: Decimal,
    ratio_destruccion_total_pct: Decimal,
    es_destruccion_total: bool,
    bloqueada_por_fraude: bool,
    aprobado_por_user_id: UUID,
    aprobado_por_email: str,
    aprobado_en: datetime,
    codigo_taller_asignado: str | None = None,
    motivo: str | None = None,
) -> dict[str, Any]:
    """Construye el payload determinístico de asiento contable / orden de pago para ERP."""
    if decision == SignOffDecision.RECHAZAR:
        tipo_orden = "CIERRE_RECHAZO"
        neto_erp = ZERO_ARS
    elif decision == SignOffDecision.CONFIRMAR_DESTRUCCION_TOTAL:
        tipo_orden = "INDEMNIZACION_DESTRUCCION_TOTAL"
        neto_erp = quantize_money(monto_a_indemnizar_neto)
    else:
        tipo_orden = "ORDEN_REPARACION_Y_PAGO"
        neto_erp = quantize_money(monto_a_indemnizar_neto)

    aprobado_utc = (
        aprobado_en.replace(tzinfo=UTC)
        if aprobado_en.tzinfo is None
        else aprobado_en.astimezone(UTC)
    )
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "tipo_orden": tipo_orden,
        "decision": decision.value,
        "liquidacion_id": str(liquidacion_id),
        "siniestro_id": str(siniestro_id),
        "numero_siniestro": numero_siniestro,
        "numero_poliza": numero_poliza,
        "vin": vin,
        "patente": patente,
        "moneda": "ARS",
        "total_presupuesto_taller": str(quantize_money(total_presupuesto_taller)),
        "total_baremo_cesvi": str(quantize_money(total_baremo_cesvi)),
        "ahorro_sobreprecio_detectado": str(quantize_money(ahorro_sobreprecio_detectado)),
        "monto_franquicia_aplicada": str(quantize_money(monto_franquicia_aplicada)),
        "monto_a_indemnizar_neto": str(neto_erp),
        "suma_asegurada_referencia": str(quantize_money(suma_asegurada_referencia)),
        "ratio_destruccion_total_pct": str(quantize_money(ratio_destruccion_total_pct)),
        "es_destruccion_total": es_destruccion_total,
        "bloqueada_por_fraude": bloqueada_por_fraude,
        "codigo_taller_asignado": codigo_taller_asignado,
        "motivo": mask_pii(motivo) if motivo else None,
        "aprobado_por_user_id": str(aprobado_por_user_id),
        "aprobado_por_email": aprobado_por_email,
        "aprobado_en_utc": aprobado_utc.isoformat(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["sha256_integrity"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


def _extract_preexisting_pieces(vehiculo: Vehiculo) -> frozenset[PieceCode]:
    """Extrae códigos de piezas con daños preexistentes desde la inspección previa de póliza."""
    codes: set[PieceCode] = set()
    for foto in vehiculo.fotos_inspeccion_previa:
        for entry in foto.danos_preexistentes_json or []:
            if not isinstance(entry, dict):
                continue
            raw_code = entry.get("piece_id") or entry.get("codigo_pieza")
            if not raw_code:
                continue
            try:
                codes.add(PieceCode(str(raw_code)))
            except ValueError:
                continue
    return frozenset(codes)


def _settlement_snapshot(liq: LiquidacionOficial, siniestro: Siniestro) -> dict[str, Any]:
    """Serializa el estado financiero de una liquidación para trazabilidad en AuditLog."""
    return {
        "siniestro_id": str(siniestro.id),
        "estado_siniestro": siniestro.estado,
        "reserva_economica_acid": str(quantize_money(siniestro.reserva_economica_acid)),
        "liquidacion_id": str(liq.id),
        "estado_liquidacion": liq.estado,
        "total_presupuesto_taller": str(quantize_money(liq.total_presupuesto_taller)),
        "total_baremo_cesvi": str(quantize_money(liq.total_baremo_cesvi)),
        "ahorro_sobreprecio_detectado": str(quantize_money(liq.ahorro_sobreprecio_detectado)),
        "monto_franquicia_aplicada": str(quantize_money(liq.monto_franquicia_aplicada)),
        "monto_a_indemnizar_neto": str(quantize_money(liq.monto_a_indemnizar_neto)),
        "ratio_destruccion_total_pct": str(quantize_money(liq.ratio_destruccion_total_pct)),
        "es_destruccion_total": liq.es_destruccion_total,
        "bloqueada_por_fraude": liq.bloqueada_por_fraude,
        "desglose_auditoria_json": list(liq.desglose_auditoria_json or []),
    }


def _parse_audit_lines_from_json(
    raw_items: Sequence[dict[str, Any]] | None,
) -> list[SettlementAuditLineItem]:
    """Valida renglones JSONB hacia SettlementAuditLineItem tolerando filas seed resumidas."""
    parsed: list[SettlementAuditLineItem] = []
    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        try:
            parsed.append(SettlementAuditLineItem.model_validate(raw))
            continue
        except ValidationError:
            pass

        piece = PieceCode(str(raw["codigo_pieza"]))
        audit_status = ItemAuditStatus(str(raw.get("status", ItemAuditStatus.APROBADO_BAREMO)))
        cotizado = quantize_money(Decimal(str(raw.get("cotizado_ars", "0.00"))))
        homologado = quantize_money(Decimal(str(raw.get("homologado_ars", "0.00"))))
        parsed.append(
            SettlementAuditLineItem(
                codigo_pieza=piece,
                display_name=PIECE_DISPLAY_NAMES.get(piece, piece.value),
                status=audit_status,
                accion_cotizada=None,
                accion_oficial=None,
                severidad_fisica=None,
                horas_chapa_cotizadas=ZERO_ARS,
                horas_chapa_baremo=ZERO_ARS,
                panos_pintura_cotizados=ZERO_ARS,
                panos_pintura_baremo=ZERO_ARS,
                costo_repuesto_cotizado=ZERO_ARS,
                costo_repuesto_oem_ars=ZERO_ARS,
                numero_parte_oem=None,
                costo_mano_obra_baremo_ars=homologado,
                cotizado_ars=cotizado,
                homologado_ars=homologado,
                desvio_ars=quantize_money(cotizado - homologado),
                presente_en_inspeccion_previa=(
                    audit_status == ItemAuditStatus.EXCLUIDO_PREEXISTENCIA
                ),
                ajuste_manual_aplicado=False,
                nota=str(raw.get("nota", "Renglón migrado desde liquidación previa.")),
            )
        )
    return parsed


def _to_settlement_response(
    *,
    liq: LiquidacionOficial,
    siniestro: Siniestro,
    poliza: Poliza,
    audit_lines: Sequence[SettlementAuditLineItem],
    audit_log_id: UUID | None = None,
) -> SettlementResponse:
    """Construye la respuesta pública SettlementResponse desde entidades persistidas."""
    return SettlementResponse(
        id=liq.id,
        siniestro_id=siniestro.id,
        numero_siniestro=siniestro.numero_siniestro,
        estado_siniestro=SiniestroEstado(siniestro.estado),
        estado_liquidacion=LiquidacionEstado(liq.estado),
        dictamen_ia_id=liq.dictamen_ia_id,
        presupuesto_taller_id=liq.presupuesto_taller_id,
        total_presupuesto_taller=liq.total_presupuesto_taller,
        total_baremo_cesvi=liq.total_baremo_cesvi,
        ahorro_sobreprecio_detectado=liq.ahorro_sobreprecio_detectado,
        tipo_franquicia=FranquiciaTipo(poliza.tipo_franquicia),
        valor_franquicia_poliza=poliza.valor_franquicia,
        monto_franquicia_aplicada=liq.monto_franquicia_aplicada,
        monto_a_indemnizar_neto=liq.monto_a_indemnizar_neto,
        suma_asegurada_referencia=liq.suma_asegurada_referencia,
        ratio_destruccion_total_pct=liq.ratio_destruccion_total_pct,
        es_destruccion_total=liq.es_destruccion_total,
        bloqueada_por_fraude=liq.bloqueada_por_fraude,
        twin_claim_id=siniestro.twin_claim_id,
        sla_art56=evaluate_sla_art56(
            siniestro.fecha_denuncia,
            siniestro.sla_vencimiento_art56,
        ),
        desglose_auditoria=list(audit_lines),
        aprobado_por_user_id=liq.aprobado_por_user_id,
        aprobado_en=liq.aprobado_en,
        erp_payload_json=liq.erp_payload_json,
        audit_log_id=audit_log_id,
    )


async def _load_locked_claim(
    db: AsyncSession,
    *,
    claim_id: UUID,
    tenant_id: UUID,
) -> tuple[Siniestro, Vehiculo, Poliza]:
    """Bloquea el siniestro con SELECT ... FOR UPDATE y carga su vehículo y póliza."""
    claim_stmt = (
        select(Siniestro)
        .where(Siniestro.id == claim_id, Siniestro.tenant_id == tenant_id)
        .with_for_update()
    )
    siniestro = (await db.execute(claim_stmt)).scalar_one_or_none()
    if siniestro is None:
        raise SettlementNotFoundError("Siniestro no encontrado dentro del tenant activo.")

    veh_stmt = (
        select(Vehiculo)
        .options(
            selectinload(Vehiculo.poliza),
            selectinload(Vehiculo.fotos_inspeccion_previa),
        )
        .where(
            Vehiculo.id == siniestro.vehiculo_id,
            Vehiculo.tenant_id == tenant_id,
        )
    )
    vehiculo = (await db.execute(veh_stmt)).scalar_one_or_none()
    if vehiculo is None or vehiculo.poliza is None:
        raise SettlementValidationError(
            "El siniestro no posee vehículo o póliza asociada para liquidar."
        )
    return siniestro, vehiculo, vehiculo.poliza


async def _is_fraud_cleared_for_claim(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    claim_id: UUID,
    latest_dictamen_created_at: datetime | None,
) -> bool:
    """Indica si el GERENTE_ANTIFRAUDE absolvió la alerta vigente para el último dictamen."""
    last_clear = (
        await db.execute(
            select(AuditLog)
            .where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.siniestro_id == claim_id,
                AuditLog.accion == "ANTIFRAUD_FALSE_POSITIVE_CLEARED",
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        )
    ).scalars().first()
    if last_clear is None:
        return False
    if latest_dictamen_created_at is None:
        return True
    return last_clear.created_at >= latest_dictamen_created_at


async def calculate_and_persist_settlement(
    db: AsyncSession,
    *,
    claim_id: UUID,
    current_user: User,
    request_body: SettlementCalculateRequest | None = None,
    settings: Settings | None = None,
    request_id: str | None = None,
    ip_origen: str | None = None,
) -> SettlementResponse:
    """Ejecuta el cálculo determinístico CESVI/VIN y persiste LiquidacionOficial + AuditLog."""
    cfg = settings or get_settings()
    tenant_id = current_user.tenant_id
    siniestro, vehiculo, poliza = await _load_locked_claim(
        db,
        claim_id=claim_id,
        tenant_id=tenant_id,
    )

    if siniestro.estado in {
        SiniestroEstado.LIQUIDADO_OFICIAL.value,
        SiniestroEstado.RECHAZADO.value,
    }:
        raise SettlementConflictError(
            f"No se puede recalcular un siniestro en estado '{siniestro.estado}'."
        )

    existing_liq = (
        await db.execute(
            select(LiquidacionOficial).where(
                LiquidacionOficial.siniestro_id == claim_id,
                LiquidacionOficial.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if existing_liq is not None and existing_liq.estado in {
        LiquidacionEstado.APROBADA_OFICIAL.value,
        LiquidacionEstado.RECHAZADA.value,
    }:
        raise SettlementConflictError(
            f"La liquidación oficial ya se encuentra cerrada en estado '{existing_liq.estado}'."
        )

    if poliza.estado != PolizaEstado.VIGENTE.value:
        raise SettlementValidationError(
            f"No se puede liquidar una póliza en estado '{poliza.estado}'."
        )

    dictamen_stmt = (
        select(DictamenPericialIA)
        .options(selectinload(DictamenPericialIA.detecciones))
        .where(
            DictamenPericialIA.siniestro_id == claim_id,
            DictamenPericialIA.tenant_id == tenant_id,
        )
    )
    if request_body is not None and request_body.dictamen_ia_id is not None:
        dictamen_stmt = dictamen_stmt.where(DictamenPericialIA.id == request_body.dictamen_ia_id)
    else:
        dictamen_stmt = dictamen_stmt.order_by(
            DictamenPericialIA.created_at.desc(),
            DictamenPericialIA.id.desc(),
        )
    dictamen = (await db.execute(dictamen_stmt)).scalars().first()
    if (
        request_body is not None
        and request_body.dictamen_ia_id is not None
        and dictamen is None
    ):
        raise SettlementNotFoundError("El dictamen IA indicado no existe para este siniestro.")
    if dictamen is None and not siniestro.flag_sospecha_fraude:
        raise SettlementValidationError(
            "El siniestro debe contar con un dictamen pericial IA antes de liquidar."
        )

    presup_stmt = (
        select(PresupuestoTaller)
        .options(selectinload(PresupuestoTaller.items))
        .where(
            PresupuestoTaller.siniestro_id == claim_id,
            PresupuestoTaller.tenant_id == tenant_id,
        )
    )
    if request_body is not None and request_body.presupuesto_taller_id is not None:
        presup_stmt = presup_stmt.where(PresupuestoTaller.id == request_body.presupuesto_taller_id)
    else:
        presup_stmt = presup_stmt.order_by(
            PresupuestoTaller.created_at.desc(),
            PresupuestoTaller.id.desc(),
        )
    presupuesto = (await db.execute(presup_stmt)).scalars().first()
    if (
        request_body is not None
        and request_body.presupuesto_taller_id is not None
        and presupuesto is None
    ):
        raise SettlementNotFoundError("El presupuesto de taller indicado no existe.")

    baremo_by_key, vin_parts_by_piece, _ = await _load_baremo_and_vin_catalogs(
        db,
        tenant_id=tenant_id,
        vin_prefix=vehiculo.vin[:8],
    )

    detections = (
        [
            DetectionInput(
                codigo_pieza=PieceCode(det.codigo_pieza),
                severidad_fisica=PhysicalSeverity(det.severidad_fisica),
                accion_tecnica_prescrita=TechnicalAction(det.accion_tecnica_prescrita),
                requiere_reemplazo=det.requiere_reemplazo,
                presente_en_inspeccion_previa=det.presente_en_inspeccion_previa,
                display_name=det.display_name,
            )
            for det in dictamen.detecciones
        ]
        if dictamen is not None
        else []
    )
    budget_items = (
        [
            BudgetItemInput(
                codigo_pieza=PieceCode(item.codigo_pieza),
                descripcion_taller=item.descripcion_taller,
                accion_cotizada=TechnicalAction(item.accion_cotizada),
                horas_chapa_cotizadas=item.horas_chapa_cotizadas,
                panos_pintura_cotizados=item.panos_pintura_cotizados,
                costo_repuesto_cotizado=item.costo_repuesto_cotizado,
                costo_mano_obra_cotizado=item.costo_mano_obra_cotizado,
                subtotal_item_cotizado=item.subtotal_item_cotizado,
            )
            for item in presupuesto.items
        ]
        if presupuesto is not None
        else []
    )

    max_cosine = dictamen.max_cosine_similarity if dictamen is not None else Decimal("0.0000")
    fraud_cleared = False
    if not siniestro.flag_sospecha_fraude:
        fraud_cleared = await _is_fraud_cleared_for_claim(
            db,
            tenant_id=tenant_id,
            claim_id=claim_id,
            latest_dictamen_created_at=dictamen.created_at if dictamen is not None else None,
        )
    fraud_flag = bool(
        siniestro.flag_sospecha_fraude
        or (not fraud_cleared and dictamen is not None and dictamen.duplicate_detected)
    )
    twin_claim_id = siniestro.twin_claim_id or (
        dictamen.twin_claim_id if dictamen is not None else None
    )

    computation = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=poliza.suma_asegurada,
                tipo_franquicia=FranquiciaTipo(poliza.tipo_franquicia),
                valor_franquicia=poliza.valor_franquicia,
            ),
            detections=detections,
            budget_items=budget_items,
            baremo_by_key=baremo_by_key,
            vin_parts_by_piece=vin_parts_by_piece,
            preexisting_piece_codes=_extract_preexisting_pieces(vehiculo),
            flag_sospecha_fraude=fraud_flag,
            fraud_cleared_by_manager=fraud_cleared,
            max_cosine_similarity=max_cosine,
            fraud_cosine_threshold=Decimal(str(cfg.fraud_cosine_threshold)),
            twin_claim_id=twin_claim_id,
        )
    )

    prev_snapshot = (
        _settlement_snapshot(existing_liq, siniestro) if existing_liq is not None else None
    )
    serialized_desglose = [line.model_dump(mode="json") for line in computation.desglose_auditoria]

    if existing_liq is None:
        liq = LiquidacionOficial(
            id=uuid4(),
            tenant_id=tenant_id,
            siniestro_id=claim_id,
            dictamen_ia_id=dictamen.id if dictamen is not None else None,
            presupuesto_taller_id=presupuesto.id if presupuesto is not None else None,
            estado=computation.estado_liquidacion.value,
            total_presupuesto_taller=computation.total_presupuesto_taller,
            total_baremo_cesvi=computation.total_baremo_cesvi,
            ahorro_sobreprecio_detectado=computation.ahorro_sobreprecio_detectado,
            monto_franquicia_aplicada=computation.monto_franquicia_aplicada,
            monto_a_indemnizar_neto=computation.monto_a_indemnizar_neto,
            suma_asegurada_referencia=computation.suma_asegurada_referencia,
            ratio_destruccion_total_pct=computation.ratio_destruccion_total_pct,
            es_destruccion_total=computation.es_destruccion_total,
            bloqueada_por_fraude=computation.bloqueada_por_fraude,
            desglose_auditoria_json=serialized_desglose,
        )
        db.add(liq)
    else:
        liq = existing_liq
        liq.dictamen_ia_id = dictamen.id if dictamen is not None else None
        liq.presupuesto_taller_id = presupuesto.id if presupuesto is not None else None
        liq.estado = computation.estado_liquidacion.value
        liq.total_presupuesto_taller = computation.total_presupuesto_taller
        liq.total_baremo_cesvi = computation.total_baremo_cesvi
        liq.ahorro_sobreprecio_detectado = computation.ahorro_sobreprecio_detectado
        liq.monto_franquicia_aplicada = computation.monto_franquicia_aplicada
        liq.monto_a_indemnizar_neto = computation.monto_a_indemnizar_neto
        liq.suma_asegurada_referencia = computation.suma_asegurada_referencia
        liq.ratio_destruccion_total_pct = computation.ratio_destruccion_total_pct
        liq.es_destruccion_total = computation.es_destruccion_total
        liq.bloqueada_por_fraude = computation.bloqueada_por_fraude
        liq.desglose_auditoria_json = serialized_desglose
        liq.aprobado_por_user_id = None
        liq.aprobado_en = None
        liq.erp_payload_json = None

    siniestro.estado = computation.estado_siniestro.value
    siniestro.reserva_economica_acid = computation.monto_a_indemnizar_neto
    siniestro.flag_destruccion_total = computation.es_destruccion_total
    siniestro.flag_sospecha_fraude = computation.bloqueada_por_fraude
    if twin_claim_id is not None and siniestro.twin_claim_id is None:
        siniestro.twin_claim_id = twin_claim_id

    await db.flush()

    audit_entry = AuditLog(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=current_user.id,
        siniestro_id=siniestro.id,
        entidad="liquidaciones_oficiales",
        entidad_id=str(liq.id),
        accion="SETTLEMENT_CALCULATE",
        motivo="Cálculo determinístico CESVI/VIN/Franquicia/DT 80%.",
        valores_anteriores_json=prev_snapshot,
        valores_nuevos_json=_settlement_snapshot(liq, siniestro),
        request_id=request_id,
        ip_origen=ip_origen,
    )
    db.add(audit_entry)
    await db.flush()

    return _to_settlement_response(
        liq=liq,
        siniestro=siniestro,
        poliza=poliza,
        audit_lines=computation.desglose_auditoria,
        audit_log_id=audit_entry.id,
    )


async def _load_baremo_and_vin_catalogs(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    vin_prefix: str,
) -> tuple[
    dict[tuple[PieceCode, PhysicalSeverity], BaremoRuleInput],
    dict[PieceCode, VinPartInput],
    BaremoCesvi | None,
]:
    """Carga determinísticamente las reglas vigentes de baremo CESVI y repuestos OEM por VIN."""
    baremo_rows = (
        (
            await db.execute(
                select(BaremoCesvi)
                .where(
                    BaremoCesvi.tenant_id == tenant_id,
                    BaremoCesvi.vigente.is_(True),
                )
                .order_by(
                    BaremoCesvi.version_baremo.desc(),
                    BaremoCesvi.created_at.desc(),
                    BaremoCesvi.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    baremo_by_key: dict[tuple[PieceCode, PhysicalSeverity], BaremoRuleInput] = {}
    for row in baremo_rows:
        key = (PieceCode(row.codigo_pieza), PhysicalSeverity(row.severidad_dano))
        if key not in baremo_by_key:
            baremo_by_key[key] = BaremoRuleInput(
                codigo_pieza=key[0],
                severidad_dano=key[1],
                accion_oficial=TechnicalAction(row.accion_oficial),
                horas_chapa_baremo=row.horas_chapa_baremo,
                panos_pintura_baremo=row.panos_pintura_baremo,
                tarifa_hora_chapa_ars=row.tarifa_hora_chapa_ars,
                tarifa_pano_pintura_ars=row.tarifa_pano_pintura_ars,
            )

    vin_rows = (
        (
            await db.execute(
                select(CatalogoRepuestosVin).where(
                    CatalogoRepuestosVin.tenant_id == tenant_id,
                    CatalogoRepuestosVin.vin_prefijo_wmi_vds == vin_prefix,
                )
            )
        )
        .scalars()
        .all()
    )
    vin_parts_by_piece: dict[PieceCode, VinPartInput] = {
        PieceCode(row.codigo_pieza): VinPartInput(
            codigo_pieza=PieceCode(row.codigo_pieza),
            numero_parte_oem=row.numero_parte_oem,
            descripcion_oem=row.descripcion_oem,
            precio_lista_oem_ars=row.precio_lista_oem_ars,
        )
        for row in vin_rows
    }
    first_baremo = baremo_rows[0] if baremo_rows else None
    return baremo_by_key, vin_parts_by_piece, first_baremo


async def adjust_settlement_with_audit(
    db: AsyncSession,
    *,
    claim_id: UUID,
    current_user: User,
    payload: SettlementAdjustRequest,
    request_id: str | None = None,
    ip_origen: str | None = None,
) -> SettlementResponse:
    """Aplica ajustes manuales auditados sobre horas/paños/repuestos y persiste en AuditLog."""
    tenant_id = current_user.tenant_id
    siniestro, vehiculo, poliza = await _load_locked_claim(
        db,
        claim_id=claim_id,
        tenant_id=tenant_id,
    )

    liq = (
        await db.execute(
            select(LiquidacionOficial).where(
                LiquidacionOficial.siniestro_id == claim_id,
                LiquidacionOficial.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if liq is None:
        raise SettlementNotFoundError(
            "El siniestro aún no posee una liquidación calculada para ajustar."
        )

    if (
        liq.bloqueada_por_fraude
        or siniestro.flag_sospecha_fraude
        or liq.estado
        in {
            LiquidacionEstado.APROBADA_OFICIAL.value,
            LiquidacionEstado.RECHAZADA.value,
            LiquidacionEstado.BLOQUEADA_ANTIFRAUDE.value,
        }
    ):
        raise SettlementConflictError(
            f"No es posible ajustar manualmente una liquidación en estado '{liq.estado}'."
        )

    baremo_by_key, vin_parts_by_piece, baremo_ref = await _load_baremo_and_vin_catalogs(
        db,
        tenant_id=tenant_id,
        vin_prefix=vehiculo.vin[:8],
    )
    if baremo_ref is None:
        raise SettlementValidationError(
            "No existen tarifas vigentes en baremo_cesvi para recalcular el ajuste manual."
        )

    prev_snapshot = _settlement_snapshot(liq, siniestro)
    raw_lines = liq.desglose_auditoria_json or []
    needs_hydration = any(
        isinstance(item, dict) and "horas_chapa_baremo" not in item for item in raw_lines
    )
    if needs_hydration:
        dictamen = None
        if liq.dictamen_ia_id is not None:
            dictamen = (
                await db.execute(
                    select(DictamenPericialIA)
                    .options(selectinload(DictamenPericialIA.detecciones))
                    .where(
                        DictamenPericialIA.id == liq.dictamen_ia_id,
                        DictamenPericialIA.tenant_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
        presupuesto = None
        if liq.presupuesto_taller_id is not None:
            presupuesto = (
                await db.execute(
                    select(PresupuestoTaller)
                    .options(selectinload(PresupuestoTaller.items))
                    .where(
                        PresupuestoTaller.id == liq.presupuesto_taller_id,
                        PresupuestoTaller.tenant_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()

        baseline = compute_deterministic_settlement(
            SettlementComputationInput(
                policy=PolicyTermsInput(
                    suma_asegurada=poliza.suma_asegurada,
                    tipo_franquicia=FranquiciaTipo(poliza.tipo_franquicia),
                    valor_franquicia=poliza.valor_franquicia,
                ),
                detections=(
                    [
                        DetectionInput(
                            codigo_pieza=PieceCode(det.codigo_pieza),
                            severidad_fisica=PhysicalSeverity(det.severidad_fisica),
                            accion_tecnica_prescrita=TechnicalAction(
                                det.accion_tecnica_prescrita
                            ),
                            requiere_reemplazo=det.requiere_reemplazo,
                            presente_en_inspeccion_previa=det.presente_en_inspeccion_previa,
                            display_name=det.display_name,
                        )
                        for det in dictamen.detecciones
                    ]
                    if dictamen is not None
                    else []
                ),
                budget_items=(
                    [
                        BudgetItemInput(
                            codigo_pieza=PieceCode(item.codigo_pieza),
                            descripcion_taller=item.descripcion_taller,
                            accion_cotizada=TechnicalAction(item.accion_cotizada),
                            horas_chapa_cotizadas=item.horas_chapa_cotizadas,
                            panos_pintura_cotizados=item.panos_pintura_cotizados,
                            costo_repuesto_cotizado=item.costo_repuesto_cotizado,
                            costo_mano_obra_cotizado=item.costo_mano_obra_cotizado,
                            subtotal_item_cotizado=item.subtotal_item_cotizado,
                        )
                        for item in presupuesto.items
                    ]
                    if presupuesto is not None
                    else []
                ),
                baremo_by_key=baremo_by_key,
                vin_parts_by_piece=vin_parts_by_piece,
                preexisting_piece_codes=_extract_preexisting_pieces(vehiculo),
                flag_sospecha_fraude=False,
                max_cosine_similarity=Decimal("0.0000"),
            )
        )
        current_lines = list(baseline.desglose_auditoria)
    else:
        current_lines = _parse_audit_lines_from_json(raw_lines)

    recalculated = apply_manual_adjustments(
        current_lines=current_lines,
        ajustes=payload.ajustes,
        policy=PolicyTermsInput(
            suma_asegurada=poliza.suma_asegurada,
            tipo_franquicia=FranquiciaTipo(poliza.tipo_franquicia),
            valor_franquicia=poliza.valor_franquicia,
        ),
        tarifa_hora_chapa_ars=baremo_ref.tarifa_hora_chapa_ars,
        tarifa_pano_pintura_ars=baremo_ref.tarifa_pano_pintura_ars,
        total_presupuesto_taller=liq.total_presupuesto_taller,
        baremo_by_key=baremo_by_key,
    )

    liq.estado = recalculated.estado_liquidacion.value
    liq.total_baremo_cesvi = recalculated.total_baremo_cesvi
    liq.ahorro_sobreprecio_detectado = recalculated.ahorro_sobreprecio_detectado
    liq.monto_franquicia_aplicada = recalculated.monto_franquicia_aplicada
    liq.monto_a_indemnizar_neto = recalculated.monto_a_indemnizar_neto
    liq.ratio_destruccion_total_pct = recalculated.ratio_destruccion_total_pct
    liq.es_destruccion_total = recalculated.es_destruccion_total
    liq.desglose_auditoria_json = [
        line.model_dump(mode="json") for line in recalculated.desglose_auditoria
    ]

    siniestro.estado = recalculated.estado_siniestro.value
    siniestro.reserva_economica_acid = recalculated.monto_a_indemnizar_neto
    siniestro.flag_destruccion_total = recalculated.es_destruccion_total

    await db.flush()

    clean_motivo = mask_pii(payload.motivo)
    audit_entry = AuditLog(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=current_user.id,
        siniestro_id=siniestro.id,
        entidad="liquidaciones_oficiales",
        entidad_id=str(liq.id),
        accion="SETTLEMENT_MANUAL_ADJUST",
        motivo=clean_motivo,
        valores_anteriores_json=prev_snapshot,
        valores_nuevos_json=_settlement_snapshot(liq, siniestro),
        request_id=request_id,
        ip_origen=ip_origen,
    )
    db.add(audit_entry)
    await db.flush()

    return _to_settlement_response(
        liq=liq,
        siniestro=siniestro,
        poliza=poliza,
        audit_lines=recalculated.desglose_auditoria,
        audit_log_id=audit_entry.id,
    )


async def sign_off_settlement_with_erp(
    db: AsyncSession,
    *,
    claim_id: UUID,
    current_user: User,
    payload: SettlementSignOffRequest,
    request_id: str | None = None,
    ip_origen: str | None = None,
) -> SettlementResponse:
    """Ejecuta el sign-off humano final, genera payload ERP y asienta AuditLog inmutable."""
    tenant_id = current_user.tenant_id
    siniestro, vehiculo, poliza = await _load_locked_claim(
        db,
        claim_id=claim_id,
        tenant_id=tenant_id,
    )

    liq = (
        await db.execute(
            select(LiquidacionOficial).where(
                LiquidacionOficial.siniestro_id == claim_id,
                LiquidacionOficial.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if liq is None:
        raise SettlementNotFoundError(
            "El siniestro no posee una liquidación calculada para aprobar o rechazar."
        )

    if liq.estado in {
        LiquidacionEstado.APROBADA_OFICIAL.value,
        LiquidacionEstado.RECHAZADA.value,
    } or siniestro.estado in {
        SiniestroEstado.LIQUIDADO_OFICIAL.value,
        SiniestroEstado.RECHAZADO.value,
    }:
        raise SettlementConflictError(
            f"La liquidación ya fue resuelta definitivamente en estado '{liq.estado}'."
        )

    if liq.bloqueada_por_fraude or siniestro.flag_sospecha_fraude:
        if payload.decision != SignOffDecision.RECHAZAR:
            raise SettlementConflictError(
                "Expediente bloqueado por alerta antifraude pgvector (EXC-03). "
                "Solo puede cerrarse con decisión RECHAZAR."
            )
        if current_user.rol != UserRole.GERENTE_ANTIFRAUDE.value:
            raise SettlementForbiddenError(
                "Solo el rol GERENTE_ANTIFRAUDE puede resolver un expediente bloqueado por fraude."
            )

    if liq.es_destruccion_total and payload.decision == SignOffDecision.APROBAR:
        raise SettlementConflictError(
            "El siniestro supera el umbral de Destrucción Total (>= 80.00%, EXC-07). "
            "Debe confirmarse con CONFIRMAR_DESTRUCCION_TOTAL o RECHAZAR."
        )

    if (
        not liq.es_destruccion_total
        and payload.decision == SignOffDecision.CONFIRMAR_DESTRUCCION_TOTAL
    ):
        raise SettlementValidationError(
            "El siniestro no alcanza el umbral de Destrucción Total (>= 80.00%)."
        )

    prev_snapshot = _settlement_snapshot(liq, siniestro)
    now_utc = datetime.now(UTC)

    erp_payload = build_erp_payload(
        liquidacion_id=liq.id,
        siniestro_id=siniestro.id,
        numero_siniestro=siniestro.numero_siniestro,
        numero_poliza=poliza.numero_poliza,
        vin=vehiculo.vin,
        patente=vehiculo.patente,
        decision=payload.decision,
        total_presupuesto_taller=liq.total_presupuesto_taller,
        total_baremo_cesvi=liq.total_baremo_cesvi,
        ahorro_sobreprecio_detectado=liq.ahorro_sobreprecio_detectado,
        monto_franquicia_aplicada=liq.monto_franquicia_aplicada,
        monto_a_indemnizar_neto=liq.monto_a_indemnizar_neto,
        suma_asegurada_referencia=liq.suma_asegurada_referencia,
        ratio_destruccion_total_pct=liq.ratio_destruccion_total_pct,
        es_destruccion_total=liq.es_destruccion_total,
        bloqueada_por_fraude=liq.bloqueada_por_fraude,
        aprobado_por_user_id=current_user.id,
        aprobado_por_email=current_user.email,
        aprobado_en=now_utc,
        codigo_taller_asignado=payload.codigo_taller_asignado,
        motivo=payload.motivo,
    )

    if payload.decision == SignOffDecision.RECHAZAR:
        liq.estado = LiquidacionEstado.RECHAZADA.value
        siniestro.estado = SiniestroEstado.RECHAZADO.value
        siniestro.reserva_economica_acid = ZERO_ARS
    elif payload.decision == SignOffDecision.CONFIRMAR_DESTRUCCION_TOTAL:
        liq.estado = LiquidacionEstado.APROBADA_OFICIAL.value
        siniestro.estado = SiniestroEstado.DESTRUCCION_TOTAL.value
        siniestro.reserva_economica_acid = quantize_money(liq.monto_a_indemnizar_neto)
    else:
        liq.estado = LiquidacionEstado.APROBADA_OFICIAL.value
        siniestro.estado = SiniestroEstado.LIQUIDADO_OFICIAL.value
        siniestro.reserva_economica_acid = quantize_money(liq.monto_a_indemnizar_neto)

    liq.aprobado_por_user_id = current_user.id
    liq.aprobado_en = now_utc
    liq.erp_payload_json = erp_payload

    await db.flush()

    audit_entry = AuditLog(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=current_user.id,
        siniestro_id=siniestro.id,
        entidad="liquidaciones_oficiales",
        entidad_id=str(liq.id),
        accion="SETTLEMENT_SIGN_OFF",
        motivo=(
            mask_pii(payload.motivo)
            if payload.motivo
            else f"Sign-off humano: {payload.decision.value}"
        ),
        valores_anteriores_json=prev_snapshot,
        valores_nuevos_json={
            **_settlement_snapshot(liq, siniestro),
            "decision": payload.decision.value,
            "aprobado_por_user_id": str(current_user.id),
            "aprobado_en": now_utc.isoformat(),
            "erp_tipo_orden": erp_payload["tipo_orden"],
            "erp_sha256_integrity": erp_payload["sha256_integrity"],
        },
        request_id=request_id,
        ip_origen=ip_origen,
    )
    db.add(audit_entry)
    await db.flush()

    parsed_lines = _parse_audit_lines_from_json(liq.desglose_auditoria_json)
    return _to_settlement_response(
        liq=liq,
        siniestro=siniestro,
        poliza=poliza,
        audit_lines=parsed_lines,
        audit_log_id=audit_entry.id,
    )


async def clear_fraud_block_with_audit(
    db: AsyncSession,
    *,
    claim_id: UUID,
    current_user: User,
    payload: FraudClearRequest,
    settings: Settings | None = None,
    request_id: str | None = None,
    ip_origen: str | None = None,
) -> SettlementResponse:
    """Desestima un falso positivo EXC-03 solo por GERENTE_ANTIFRAUDE y recalcula liquidación."""
    if current_user.rol != UserRole.GERENTE_ANTIFRAUDE.value:
        raise SettlementForbiddenError(
            "Solo el rol GERENTE_ANTIFRAUDE puede desestimar una alerta antifraude EXC-03."
        )

    cfg = settings or get_settings()
    tenant_id = current_user.tenant_id
    siniestro, vehiculo, poliza = await _load_locked_claim(
        db,
        claim_id=claim_id,
        tenant_id=tenant_id,
    )

    if siniestro.estado in {
        SiniestroEstado.LIQUIDADO_OFICIAL.value,
        SiniestroEstado.RECHAZADO.value,
    }:
        raise SettlementConflictError(
            f"No es posible absolver fraude en un siniestro finalizado ('{siniestro.estado}')."
        )

    existing_liq = (
        await db.execute(
            select(LiquidacionOficial).where(
                LiquidacionOficial.siniestro_id == claim_id,
                LiquidacionOficial.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()

    if existing_liq is not None and existing_liq.estado in {
        LiquidacionEstado.APROBADA_OFICIAL.value,
        LiquidacionEstado.RECHAZADA.value,
    }:
        raise SettlementConflictError(
            f"La liquidación ya se encuentra resuelta en estado '{existing_liq.estado}'."
        )

    is_fraud_blocked = bool(
        siniestro.flag_sospecha_fraude
        or siniestro.estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
        or (
            existing_liq is not None
            and (
                existing_liq.bloqueada_por_fraude
                or existing_liq.estado == LiquidacionEstado.BLOQUEADA_ANTIFRAUDE.value
            )
        )
    )
    if not is_fraud_blocked:
        raise SettlementConflictError(
            "El expediente no presenta un bloqueo antifraude activo para desestimar."
        )

    dictamen = (
        await db.execute(
            select(DictamenPericialIA)
            .options(selectinload(DictamenPericialIA.detecciones))
            .where(
                DictamenPericialIA.siniestro_id == claim_id,
                DictamenPericialIA.tenant_id == tenant_id,
            )
            .order_by(DictamenPericialIA.created_at.desc(), DictamenPericialIA.id.desc())
        )
    ).scalars().first()

    presupuesto = (
        await db.execute(
            select(PresupuestoTaller)
            .options(selectinload(PresupuestoTaller.items))
            .where(
                PresupuestoTaller.siniestro_id == claim_id,
                PresupuestoTaller.tenant_id == tenant_id,
            )
            .order_by(PresupuestoTaller.created_at.desc(), PresupuestoTaller.id.desc())
        )
    ).scalars().first()

    prev_snapshot: dict[str, Any] = {
        "estado_siniestro": siniestro.estado,
        "flag_sospecha_fraude": siniestro.flag_sospecha_fraude,
        "twin_claim_id": str(siniestro.twin_claim_id) if siniestro.twin_claim_id else None,
        "max_cosine_similarity_historica": (
            str(dictamen.max_cosine_similarity) if dictamen is not None else None
        ),
        "liquidacion": (
            _settlement_snapshot(existing_liq, siniestro) if existing_liq is not None else None
        ),
    }

    # Se levanta el bloqueo operativo conservando intacta la evidencia forense histórica.
    siniestro.flag_sospecha_fraude = False

    baremo_by_key, vin_parts_by_piece, _ = await _load_baremo_and_vin_catalogs(
        db,
        tenant_id=tenant_id,
        vin_prefix=vehiculo.vin[:8],
    )
    detections = (
        [
            DetectionInput(
                codigo_pieza=PieceCode(det.codigo_pieza),
                severidad_fisica=PhysicalSeverity(det.severidad_fisica),
                accion_tecnica_prescrita=TechnicalAction(det.accion_tecnica_prescrita),
                requiere_reemplazo=det.requiere_reemplazo,
                presente_en_inspeccion_previa=det.presente_en_inspeccion_previa,
                display_name=det.display_name,
            )
            for det in dictamen.detecciones
        ]
        if dictamen is not None
        else []
    )
    budget_items = (
        [
            BudgetItemInput(
                codigo_pieza=PieceCode(item.codigo_pieza),
                descripcion_taller=item.descripcion_taller,
                accion_cotizada=TechnicalAction(item.accion_cotizada),
                horas_chapa_cotizadas=item.horas_chapa_cotizadas,
                panos_pintura_cotizados=item.panos_pintura_cotizados,
                costo_repuesto_cotizado=item.costo_repuesto_cotizado,
                costo_mano_obra_cotizado=item.costo_mano_obra_cotizado,
                subtotal_item_cotizado=item.subtotal_item_cotizado,
            )
            for item in presupuesto.items
        ]
        if presupuesto is not None
        else []
    )

    max_cosine = dictamen.max_cosine_similarity if dictamen is not None else Decimal("0.0000")
    twin_claim_id = siniestro.twin_claim_id or (
        dictamen.twin_claim_id if dictamen is not None else None
    )
    computation = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=poliza.suma_asegurada,
                tipo_franquicia=FranquiciaTipo(poliza.tipo_franquicia),
                valor_franquicia=poliza.valor_franquicia,
            ),
            detections=detections,
            budget_items=budget_items,
            baremo_by_key=baremo_by_key,
            vin_parts_by_piece=vin_parts_by_piece,
            preexisting_piece_codes=_extract_preexisting_pieces(vehiculo),
            flag_sospecha_fraude=False,
            fraud_cleared_by_manager=True,
            max_cosine_similarity=max_cosine,
            fraud_cosine_threshold=Decimal(str(cfg.fraud_cosine_threshold)),
            twin_claim_id=twin_claim_id,
        )
    )

    serialized_desglose = [line.model_dump(mode="json") for line in computation.desglose_auditoria]
    if existing_liq is None:
        liq = LiquidacionOficial(
            id=uuid4(),
            tenant_id=tenant_id,
            siniestro_id=claim_id,
            dictamen_ia_id=dictamen.id if dictamen is not None else None,
            presupuesto_taller_id=presupuesto.id if presupuesto is not None else None,
            estado=computation.estado_liquidacion.value,
            total_presupuesto_taller=computation.total_presupuesto_taller,
            total_baremo_cesvi=computation.total_baremo_cesvi,
            ahorro_sobreprecio_detectado=computation.ahorro_sobreprecio_detectado,
            monto_franquicia_aplicada=computation.monto_franquicia_aplicada,
            monto_a_indemnizar_neto=computation.monto_a_indemnizar_neto,
            suma_asegurada_referencia=computation.suma_asegurada_referencia,
            ratio_destruccion_total_pct=computation.ratio_destruccion_total_pct,
            es_destruccion_total=computation.es_destruccion_total,
            bloqueada_por_fraude=False,
            desglose_auditoria_json=serialized_desglose,
        )
        db.add(liq)
    else:
        liq = existing_liq
        liq.dictamen_ia_id = dictamen.id if dictamen is not None else None
        liq.presupuesto_taller_id = presupuesto.id if presupuesto is not None else None
        liq.estado = computation.estado_liquidacion.value
        liq.total_presupuesto_taller = computation.total_presupuesto_taller
        liq.total_baremo_cesvi = computation.total_baremo_cesvi
        liq.ahorro_sobreprecio_detectado = computation.ahorro_sobreprecio_detectado
        liq.monto_franquicia_aplicada = computation.monto_franquicia_aplicada
        liq.monto_a_indemnizar_neto = computation.monto_a_indemnizar_neto
        liq.suma_asegurada_referencia = computation.suma_asegurada_referencia
        liq.ratio_destruccion_total_pct = computation.ratio_destruccion_total_pct
        liq.es_destruccion_total = computation.es_destruccion_total
        liq.bloqueada_por_fraude = False
        liq.desglose_auditoria_json = serialized_desglose
        liq.aprobado_por_user_id = None
        liq.aprobado_en = None
        liq.erp_payload_json = None

    siniestro.estado = computation.estado_siniestro.value
    siniestro.reserva_economica_acid = computation.monto_a_indemnizar_neto
    siniestro.flag_destruccion_total = computation.es_destruccion_total

    await db.flush()

    clean_motivo = mask_pii(payload.motivo)
    audit_entry = AuditLog(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=current_user.id,
        siniestro_id=siniestro.id,
        entidad="siniestros",
        entidad_id=str(siniestro.id),
        accion="ANTIFRAUD_FALSE_POSITIVE_CLEARED",
        motivo=clean_motivo,
        valores_anteriores_json=prev_snapshot,
        valores_nuevos_json={
            "estado_siniestro": siniestro.estado,
            "flag_sospecha_fraude": False,
            "twin_claim_id_revisado": str(twin_claim_id) if twin_claim_id else None,
            "max_cosine_similarity_historica": str(max_cosine),
            "cleared_by_user_id": str(current_user.id),
            "cleared_by_email": current_user.email,
            "liquidacion": _settlement_snapshot(liq, siniestro),
        },
        request_id=request_id,
        ip_origen=ip_origen,
    )
    db.add(audit_entry)
    await db.flush()

    return _to_settlement_response(
        liq=liq,
        siniestro=siniestro,
        poliza=poliza,
        audit_lines=computation.desglose_auditoria,
        audit_log_id=audit_entry.id,
    )


async def reject_fraud_claim_with_audit(
    db: AsyncSession,
    *,
    claim_id: UUID,
    current_user: User,
    payload: FraudRejectRequest,
    request_id: str | None = None,
    ip_origen: str | None = None,
) -> SettlementResponse:
    """Confirma fraude EXC-03 exclusivamente por GERENTE_ANTIFRAUDE y rechaza el siniestro."""
    if current_user.rol != UserRole.GERENTE_ANTIFRAUDE.value:
        raise SettlementForbiddenError(
            "Solo el rol GERENTE_ANTIFRAUDE puede confirmar fraude y rechazar el siniestro."
        )

    tenant_id = current_user.tenant_id
    siniestro, vehiculo, poliza = await _load_locked_claim(
        db,
        claim_id=claim_id,
        tenant_id=tenant_id,
    )

    if siniestro.estado in {
        SiniestroEstado.LIQUIDADO_OFICIAL.value,
        SiniestroEstado.RECHAZADO.value,
    }:
        raise SettlementConflictError(
            f"No es posible rechazar por fraude un siniestro finalizado ('{siniestro.estado}')."
        )

    existing_liq = (
        await db.execute(
            select(LiquidacionOficial).where(
                LiquidacionOficial.siniestro_id == claim_id,
                LiquidacionOficial.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()

    if existing_liq is not None and existing_liq.estado in {
        LiquidacionEstado.APROBADA_OFICIAL.value,
        LiquidacionEstado.RECHAZADA.value,
    }:
        raise SettlementConflictError(
            f"La liquidación ya se encuentra resuelta en estado '{existing_liq.estado}'."
        )

    is_fraud_blocked = bool(
        siniestro.flag_sospecha_fraude
        or siniestro.estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
        or (
            existing_liq is not None
            and (
                existing_liq.bloqueada_por_fraude
                or existing_liq.estado == LiquidacionEstado.BLOQUEADA_ANTIFRAUDE.value
            )
        )
    )
    if not is_fraud_blocked:
        raise SettlementConflictError(
            "El expediente no presenta un bloqueo antifraude activo para confirmar rechazo."
        )

    dictamen = (
        await db.execute(
            select(DictamenPericialIA)
            .options(selectinload(DictamenPericialIA.detecciones))
            .where(
                DictamenPericialIA.siniestro_id == claim_id,
                DictamenPericialIA.tenant_id == tenant_id,
            )
            .order_by(DictamenPericialIA.created_at.desc(), DictamenPericialIA.id.desc())
        )
    ).scalars().first()

    presupuesto = (
        await db.execute(
            select(PresupuestoTaller)
            .options(selectinload(PresupuestoTaller.items))
            .where(
                PresupuestoTaller.siniestro_id == claim_id,
                PresupuestoTaller.tenant_id == tenant_id,
            )
            .order_by(PresupuestoTaller.created_at.desc(), PresupuestoTaller.id.desc())
        )
    ).scalars().first()

    prev_snapshot: dict[str, Any] = {
        "estado_siniestro": siniestro.estado,
        "flag_sospecha_fraude": siniestro.flag_sospecha_fraude,
        "twin_claim_id": str(siniestro.twin_claim_id) if siniestro.twin_claim_id else None,
        "max_cosine_similarity_historica": (
            str(dictamen.max_cosine_similarity) if dictamen is not None else None
        ),
        "liquidacion": (
            _settlement_snapshot(existing_liq, siniestro) if existing_liq is not None else None
        ),
    }

    now_utc = datetime.now(UTC)
    clean_motivo = mask_pii(payload.motivo)
    total_presup = (
        quantize_money(presupuesto.total_presupuestado) if presupuesto is not None else ZERO_ARS
    )
    suma_asegurada = quantize_money(poliza.suma_asegurada)

    if existing_liq is None:
        liq = LiquidacionOficial(
            id=uuid4(),
            tenant_id=tenant_id,
            siniestro_id=claim_id,
            dictamen_ia_id=dictamen.id if dictamen is not None else None,
            presupuesto_taller_id=presupuesto.id if presupuesto is not None else None,
            estado=LiquidacionEstado.RECHAZADA.value,
            total_presupuesto_taller=total_presup,
            total_baremo_cesvi=ZERO_ARS,
            ahorro_sobreprecio_detectado=total_presup,
            monto_franquicia_aplicada=ZERO_ARS,
            monto_a_indemnizar_neto=ZERO_ARS,
            suma_asegurada_referencia=suma_asegurada,
            ratio_destruccion_total_pct=ZERO_ARS,
            es_destruccion_total=False,
            bloqueada_por_fraude=True,
            desglose_auditoria_json=[],
        )
        db.add(liq)
    else:
        liq = existing_liq
        liq.estado = LiquidacionEstado.RECHAZADA.value
        liq.bloqueada_por_fraude = True
        liq.monto_franquicia_aplicada = ZERO_ARS
        liq.monto_a_indemnizar_neto = ZERO_ARS
        liq.es_destruccion_total = False

    erp_payload = build_erp_payload(
        liquidacion_id=liq.id,
        siniestro_id=siniestro.id,
        numero_siniestro=siniestro.numero_siniestro,
        numero_poliza=poliza.numero_poliza,
        vin=vehiculo.vin,
        patente=vehiculo.patente,
        decision=SignOffDecision.RECHAZAR,
        total_presupuesto_taller=liq.total_presupuesto_taller,
        total_baremo_cesvi=liq.total_baremo_cesvi,
        ahorro_sobreprecio_detectado=liq.ahorro_sobreprecio_detectado,
        monto_franquicia_aplicada=ZERO_ARS,
        monto_a_indemnizar_neto=ZERO_ARS,
        suma_asegurada_referencia=liq.suma_asegurada_referencia,
        ratio_destruccion_total_pct=liq.ratio_destruccion_total_pct,
        es_destruccion_total=False,
        bloqueada_por_fraude=True,
        aprobado_por_user_id=current_user.id,
        aprobado_por_email=current_user.email,
        aprobado_en=now_utc,
        motivo=clean_motivo,
    )
    liq.erp_payload_json = erp_payload
    liq.aprobado_por_user_id = current_user.id
    liq.aprobado_en = now_utc

    siniestro.estado = SiniestroEstado.RECHAZADO.value
    siniestro.flag_sospecha_fraude = True
    siniestro.flag_destruccion_total = False
    siniestro.reserva_economica_acid = ZERO_ARS

    await db.flush()

    max_cosine = dictamen.max_cosine_similarity if dictamen is not None else Decimal("0.0000")
    twin_claim_id = siniestro.twin_claim_id or (
        dictamen.twin_claim_id if dictamen is not None else None
    )
    audit_entry = AuditLog(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=current_user.id,
        siniestro_id=siniestro.id,
        entidad="siniestros",
        entidad_id=str(siniestro.id),
        accion="FRAUD_CONFIRMED_REJECTED",
        motivo=clean_motivo,
        valores_anteriores_json=prev_snapshot,
        valores_nuevos_json={
            "estado_siniestro": siniestro.estado,
            "flag_sospecha_fraude": True,
            "twin_claim_id_confirmado": str(twin_claim_id) if twin_claim_id else None,
            "max_cosine_similarity_historica": str(max_cosine),
            "rejected_by_user_id": str(current_user.id),
            "rejected_by_email": current_user.email,
            "erp_tipo_orden": erp_payload["tipo_orden"],
            "erp_sha256_integrity": erp_payload["sha256_integrity"],
            "liquidacion": _settlement_snapshot(liq, siniestro),
        },
        request_id=request_id,
        ip_origen=ip_origen,
    )
    db.add(audit_entry)
    await db.flush()

    parsed_lines = _parse_audit_lines_from_json(liq.desglose_auditoria_json)
    return _to_settlement_response(
        liq=liq,
        siniestro=siniestro,
        poliza=poliza,
        audit_lines=parsed_lines,
        audit_log_id=audit_entry.id,
    )
