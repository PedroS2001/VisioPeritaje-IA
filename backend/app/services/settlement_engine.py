"""Motor determinístico puro de liquidación CESVI, OEM por VIN, franquicia, DT 80% y SLA Art. 56."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from fastapi import status

from app.models.enums import (
    FranquiciaTipo,
    ItemAuditStatus,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    SiniestroEstado,
    TechnicalAction,
)
from app.schemas.settlement import (
    SettlementAuditLineItem,
    SettlementItemAdjustmentInput,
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

    fraud_blocked = inp.flag_sospecha_fraude or (
        inp.max_cosine_similarity >= inp.fraud_cosine_threshold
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

    tarifa_hora = quantize_money(tarifa_hora_chapa_ars)
    tarifa_pano = quantize_money(tarifa_pano_pintura_ars)
    adj_by_piece = {adj.codigo_pieza: adj for adj in ajustes}

    updated_lines: list[SettlementAuditLineItem] = []
    for line in current_lines:
        adj = adj_by_piece.get(line.codigo_pieza)
        if adj is None:
            updated_lines.append(line)
            continue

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
            nota = adj.nota_ajuste or "Ítem excluido manualmente por perito auditor."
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

        if line.cotizado_ars > homologado:
            if (
                line.panos_pintura_cotizados > panos
                and line.horas_chapa_cotizadas <= horas
                and line.costo_repuesto_cotizado <= repuesto
            ):
                new_status = ItemAuditStatus.AJUSTADO_PANOS
            else:
                new_status = ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO
        else:
            new_status = ItemAuditStatus.APROBADO_BAREMO

        nota = adj.nota_ajuste or f"Ajuste manual auditado ({horas}h chapa, {panos} paños)."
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
        "motivo": motivo,
        "aprobado_por_user_id": str(aprobado_por_user_id),
        "aprobado_por_email": aprobado_por_email,
        "aprobado_en_utc": aprobado_utc.isoformat(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["sha256_integrity"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload
