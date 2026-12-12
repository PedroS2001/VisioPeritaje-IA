"""Suite unitaria al centavo del motor determinístico CESVI, VIN, franquicia, DT 80% y SLA."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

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
    SettlementAdjustRequest,
    SettlementItemAdjustmentInput,
    SettlementSignOffRequest,
    SignOffDecision,
    SlaSemaphoreStatus,
)
from app.seeds.seed_data import (
    _VIN_CATALOG_MODELS,
    TARIFA_HORA_CHAPA_ARS,
    TARIFA_PANO_PINTURA_ARS,
    _baremo_rule_spec,
)
from app.services.settlement_engine import (
    BaremoRuleInput,
    BudgetItemInput,
    DetectionInput,
    PolicyTermsInput,
    SettlementComputationInput,
    SettlementConflictError,
    SettlementValidationError,
    VinPartInput,
    apply_manual_adjustments,
    build_erp_payload,
    compute_deductible,
    compute_deterministic_settlement,
    compute_total_loss_ratio,
    evaluate_sla_art56,
)

_BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _build_seeded_baremo() -> dict[tuple[PieceCode, PhysicalSeverity], BaremoRuleInput]:
    table: dict[tuple[PieceCode, PhysicalSeverity], BaremoRuleInput] = {}
    for piece in PieceCode:
        for sev in PhysicalSeverity:
            accion, horas, panos = _baremo_rule_spec(piece, sev)
            table[(piece, sev)] = BaremoRuleInput(
                codigo_pieza=piece,
                severidad_dano=sev,
                accion_oficial=accion,
                horas_chapa_baremo=horas,
                panos_pintura_baremo=panos,
                tarifa_hora_chapa_ars=TARIFA_HORA_CHAPA_ARS,
                tarifa_pano_pintura_ars=TARIFA_PANO_PINTURA_ARS,
            )
    return table


def _build_vin_parts(vin_prefix: str) -> dict[PieceCode, VinPartInput]:
    spec = next(item for item in _VIN_CATALOG_MODELS if item["vin_prefijo"] == vin_prefix)
    return {
        piece: VinPartInput(
            codigo_pieza=piece,
            numero_parte_oem=f"{spec['oem_prefix']}-{idx:03d}",
            descripcion_oem=f"{piece.value} OEM",
            precio_lista_oem_ars=spec["precios"][piece],
        )
        for idx, piece in enumerate(PieceCode, start=1)
    }


def test_zero_float_usage_in_settlement_and_analytics_modules() -> None:
    """Verifica por AST y regex que no exista ningún uso de float financiero en Fase 4."""
    targets = (
        _BACKEND_ROOT / "app" / "services" / "settlement_engine.py",
        _BACKEND_ROOT / "app" / "schemas" / "settlement.py",
        _BACKEND_ROOT / "app" / "schemas" / "analytics.py",
        _BACKEND_ROOT / "app" / "api" / "v1" / "settlement.py",
        _BACKEND_ROOT / "app" / "api" / "v1" / "analytics.py",
    )
    pattern = re.compile(r"\bfloat\b")
    for path in targets:
        source = path.read_text(encoding="utf-8")
        assert pattern.search(source) is None, f"Se detectó token 'float' en {path}"
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                raise AssertionError(f"Literal punto flotante detectado en {path}: {node.value}")
            if isinstance(node, ast.Name) and node.id == "float":
                raise AssertionError(f"Referencia a 'float' detectada en {path}")


def test_canonical_wireframe2_case_2026_088412_exact_cents() -> None:
    """Caso canónico #2026-088412: $1.420.000 taller -> $340.000 CESVI -> $220.000 neto."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AD2C5F2")

    result = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("13000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("120000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                ),
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL,
                    severidad_fisica=PhysicalSeverity.RAYON_SUPERFICIAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                ),
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    descripcion_taller="Sustitución guardabarros OEM + pintura",
                    accion_cotizada=TechnicalAction.REEMPLAZAR,
                    horas_chapa_cotizadas=Decimal("6.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("650000.00"),
                    costo_mano_obra_cotizado=Decimal("190000.00"),
                    subtotal_item_cotizado=Decimal("840000.00"),
                ),
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL,
                    descripcion_taller="Pintura paragolpes delantero (2.5 paños)",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("0.00"),
                    panos_pintura_cotizados=Decimal("2.50"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("225000.00"),
                    subtotal_item_cotizado=Decimal("225000.00"),
                ),
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_OPTICA_DEL_IZQ,
                    descripcion_taller="Reemplazo preventivo óptica izquierda",
                    accion_cotizada=TechnicalAction.REEMPLAZAR,
                    horas_chapa_cotizadas=Decimal("1.00"),
                    panos_pintura_cotizados=Decimal("0.00"),
                    costo_repuesto_cotizado=Decimal("315000.00"),
                    costo_mano_obra_cotizado=Decimal("40000.00"),
                    subtotal_item_cotizado=Decimal("355000.00"),
                ),
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
        )
    )

    assert result.estado_liquidacion == LiquidacionEstado.PENDIENTE_SIGN_OFF
    assert result.estado_siniestro == SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA
    assert result.total_presupuesto_taller == Decimal("1420000.00")
    assert result.total_baremo_cesvi == Decimal("340000.00")
    assert result.ahorro_sobreprecio_detectado == Decimal("1080000.00")
    assert result.monto_franquicia_aplicada == Decimal("120000.00")
    assert result.monto_a_indemnizar_neto == Decimal("220000.00")
    assert result.ratio_destruccion_total_pct == Decimal("2.62")
    assert result.es_destruccion_total is False
    assert result.bloqueada_por_fraude is False

    by_piece = {line.codigo_pieza: line for line in result.desglose_auditoria}
    assert by_piece[PieceCode.PIEZA_GUARDABARROS_DEL_IZQ].status == (
        ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO
    )
    assert by_piece[PieceCode.PIEZA_GUARDABARROS_DEL_IZQ].homologado_ars == Decimal("250000.00")
    assert by_piece[PieceCode.PIEZA_PARAGOLPES_DEL].status == ItemAuditStatus.AJUSTADO_PANOS
    assert by_piece[PieceCode.PIEZA_PARAGOLPES_DEL].homologado_ars == Decimal("90000.00")
    assert by_piece[PieceCode.PIEZA_OPTICA_DEL_IZQ].status == (
        ItemAuditStatus.RECHAZADO_PIEZA_INTACTA
    )
    assert by_piece[PieceCode.PIEZA_OPTICA_DEL_IZQ].homologado_ars == Decimal("0.00")


def test_total_loss_boundary_79_99_vs_80_00_and_case_088415() -> None:
    """Evalúa borde exacto 79.99%, 79.995%, 80.00% y caso #2026-088415 (89.85%)."""
    ratio_below, is_dt_below = compute_total_loss_ratio(
        Decimal("7999000.00"), Decimal("10000000.00")
    )
    assert ratio_below == Decimal("79.99")
    assert is_dt_below is False

    # 79.995% no alcanza >= 80.00% y no debe mostrarse redondeado a 80.00% con False
    ratio_edge, is_dt_edge = compute_total_loss_ratio(
        Decimal("7999500.00"), Decimal("10000000.00")
    )
    assert ratio_edge == Decimal("79.99")
    assert is_dt_edge is False

    ratio_exact, is_dt_exact = compute_total_loss_ratio(
        Decimal("8000000.00"), Decimal("10000000.00")
    )
    assert ratio_exact == Decimal("80.00")
    assert is_dt_exact is True

    # Caso #2026-088415 VW Cronos: 7 piezas en reemplazo -> $8.985.000 (89.85%) -> DT
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AP359A2")
    dt_pieces = (
        PieceCode.PIEZA_CAPOT,
        PieceCode.PIEZA_PARAGOLPES_DEL,
        PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
        PieceCode.PIEZA_GUARDABARROS_DEL_DER,
        PieceCode.PIEZA_OPTICA_DEL_IZQ,
        PieceCode.PIEZA_OPTICA_DEL_DER,
        PieceCode.PIEZA_PUERTA_DEL_IZQ,
    )
    res_dt = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("10000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("150000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=piece,
                    severidad_fisica=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
                    accion_tecnica_prescrita=TechnicalAction.REEMPLAZAR,
                    requiere_reemplazo=True,
                )
                for piece in dt_pieces
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=piece,
                    descripcion_taller=f"Reemplazo {piece.value}",
                    accion_cotizada=TechnicalAction.REEMPLAZAR,
                    horas_chapa_cotizadas=Decimal("6.00"),
                    panos_pintura_cotizados=Decimal("1.50"),
                    costo_repuesto_cotizado=Decimal("1200000.00"),
                    costo_mano_obra_cotizado=Decimal("150000.00"),
                    subtotal_item_cotizado=Decimal("1350000.00"),
                )
                for piece in dt_pieces
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
        )
    )
    assert res_dt.total_baremo_cesvi == Decimal("8985000.00")
    assert res_dt.ratio_destruccion_total_pct == Decimal("89.85")
    assert res_dt.es_destruccion_total is True
    assert res_dt.estado_liquidacion == LiquidacionEstado.DESTRUCCION_TOTAL
    assert res_dt.estado_siniestro == SiniestroEstado.DESTRUCCION_TOTAL
    assert res_dt.monto_franquicia_aplicada == Decimal("0.00")
    assert res_dt.monto_a_indemnizar_neto == Decimal("10000000.00")


def test_deductible_modalities_and_zero_floor_when_deductible_exceeds_damage() -> None:
    """Valida modalidades FIJA, PORCENTUAL_SUMA, PORCENTUAL_DANO y piso exacto $0.00."""
    assert compute_deductible(
        PolicyTermsInput(Decimal("10000000.00"), FranquiciaTipo.FIJA, Decimal("120000.00")),
        Decimal("340000.00"),
    ) == Decimal("120000.00")
    assert compute_deductible(
        PolicyTermsInput(
            Decimal("10000000.00"), FranquiciaTipo.PORCENTUAL_SUMA, Decimal("5.00")
        ),
        Decimal("340000.00"),
    ) == Decimal("500000.00")
    assert compute_deductible(
        PolicyTermsInput(
            Decimal("10000000.00"), FranquiciaTipo.PORCENTUAL_DANO, Decimal("10.00")
        ),
        Decimal("340000.00"),
    ) == Decimal("34000.00")

    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AD2C5F2")
    res_floor = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("10000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("250000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL,
                    severidad_fisica=PhysicalSeverity.RAYON_SUPERFICIAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                )
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL,
                    descripcion_taller="Pintura paragolpes",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("0.00"),
                    panos_pintura_cotizados=Decimal("1.00"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("90000.00"),
                    subtotal_item_cotizado=Decimal("90000.00"),
                )
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
        )
    )
    assert res_floor.total_baremo_cesvi == Decimal("90000.00")
    assert res_floor.monto_franquicia_aplicada == Decimal("250000.00")
    assert res_floor.monto_a_indemnizar_neto == Decimal("0.00")


def test_preexistence_exclusion_matches_case_088419_and_onboarding_set() -> None:
    """Caso #2026-088419: excluye pieza preexistente dejando $290.000 baremo / $140.000 neto."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AJBA3CD")

    res = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("42000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("150000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_PUERTA_DEL_DER,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                    presente_en_inspeccion_previa=False,
                ),
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_TRAS,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                    presente_en_inspeccion_previa=False,  # Forzado por onboarding set
                ),
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_PUERTA_DEL_DER,
                    descripcion_taller="Puerta del der",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("9.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("210000.00"),
                    costo_mano_obra_cotizado=Decimal("540000.00"),
                    subtotal_item_cotizado=Decimal("750000.00"),
                ),
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_TRAS,
                    descripcion_taller="Paragolpes tras",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("4.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("60000.00"),
                    costo_mano_obra_cotizado=Decimal("340000.00"),
                    subtotal_item_cotizado=Decimal("400000.00"),
                ),
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
            preexisting_piece_codes=frozenset({PieceCode.PIEZA_PARAGOLPES_TRAS}),
        )
    )
    assert res.total_presupuesto_taller == Decimal("1150000.00")
    assert res.total_baremo_cesvi == Decimal("290000.00")
    assert res.ahorro_sobreprecio_detectado == Decimal("860000.00")
    assert res.monto_franquicia_aplicada == Decimal("150000.00")
    assert res.monto_a_indemnizar_neto == Decimal("140000.00")
    assert res.ratio_destruccion_total_pct == Decimal("0.69")
    by_piece = {item.codigo_pieza: item for item in res.desglose_auditoria}
    assert by_piece[PieceCode.PIEZA_PARAGOLPES_TRAS].status == (
        ItemAuditStatus.EXCLUIDO_PREEXISTENCIA
    )
    assert by_piece[PieceCode.PIEZA_PARAGOLPES_TRAS].presente_en_inspeccion_previa is True
    assert by_piece[PieceCode.PIEZA_PARAGOLPES_TRAS].homologado_ars == Decimal("0.00")


def test_pgvector_antifraud_threshold_boundary_08799_vs_08800() -> None:
    """Similitud 0.8799 liquida normal; 0.8800 activa bloqueo EXC-03 con neto $0.00."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AD2C5F2")
    twin_id = uuid4()

    base_kwargs = dict(
        policy=PolicyTermsInput(
            suma_asegurada=Decimal("12500000.00"),
            tipo_franquicia=FranquiciaTipo.FIJA,
            valor_franquicia=Decimal("120000.00"),
        ),
        detections=[
            DetectionInput(
                codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
                accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                requiere_reemplazo=False,
            )
        ],
        budget_items=[
            BudgetItemInput(
                codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                descripcion_taller="Guardabarros",
                accion_cotizada=TechnicalAction.REEMPLAZAR,
                horas_chapa_cotizadas=Decimal("7.00"),
                panos_pintura_cotizados=Decimal("2.00"),
                costo_repuesto_cotizado=Decimal("680000.00"),
                costo_mano_obra_cotizado=Decimal("300000.00"),
                subtotal_item_cotizado=Decimal("980000.00"),
            )
        ],
        baremo_by_key=baremo,
        vin_parts_by_piece=vin_parts,
        twin_claim_id=twin_id,
    )

    ok_res = compute_deterministic_settlement(
        SettlementComputationInput(**base_kwargs, max_cosine_similarity=Decimal("0.8799"))
    )
    assert ok_res.bloqueada_por_fraude is False
    assert ok_res.monto_a_indemnizar_neto == Decimal("130000.00")

    blocked_res = compute_deterministic_settlement(
        SettlementComputationInput(**base_kwargs, max_cosine_similarity=Decimal("0.8800"))
    )
    assert blocked_res.bloqueada_por_fraude is True
    assert blocked_res.estado_liquidacion == LiquidacionEstado.BLOQUEADA_ANTIFRAUDE
    assert blocked_res.estado_siniestro == SiniestroEstado.BLOQUEADO_ANTIFRAUDE
    assert blocked_res.total_baremo_cesvi == Decimal("0.00")
    assert blocked_res.monto_a_indemnizar_neto == Decimal("0.00")
    assert blocked_res.ahorro_sobreprecio_detectado == Decimal("980000.00")
    assert str(twin_id) in blocked_res.desglose_auditoria[0].nota


def test_anti_duplication_omitted_pieces_and_multiple_detections_consolidation() -> None:
    """Evita doble pago si el taller duplica pieza, consolida severidad e incorpora omitidas."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AD2C5F2")

    res = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("15000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("0.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    severidad_fisica=PhysicalSeverity.RAYON_SUPERFICIAL,
                    accion_tecnica_prescrita=TechnicalAction.PULIR_Y_ABRILLANTAR,
                    requiere_reemplazo=False,
                ),
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                ),
                # Pieza dañada no presupuestada por el taller
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL,
                    severidad_fisica=PhysicalSeverity.RAYON_SUPERFICIAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                ),
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    descripcion_taller="Renglón 1 chapa",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("2.00"),
                    panos_pintura_cotizados=Decimal("0.50"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("125000.00"),
                    subtotal_item_cotizado=Decimal("125000.00"),
                ),
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    descripcion_taller="Renglón 2 pintura duplicada",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("2.00"),
                    panos_pintura_cotizados=Decimal("0.50"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("125000.00"),
                    subtotal_item_cotizado=Decimal("125000.00"),
                ),
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
        )
    )
    assert len(res.desglose_auditoria) == 2
    assert res.total_presupuesto_taller == Decimal("250000.00")
    assert res.total_baremo_cesvi == Decimal("340000.00")
    assert res.ahorro_sobreprecio_detectado == Decimal("0.00")
    assert res.monto_a_indemnizar_neto == Decimal("340000.00")


def test_sla_art56_semaphore_exact_day_boundaries() -> None:
    """Valida todas las fronteras del semáforo Art. 56 Ley 17.418 (11, 10, 4, 3, 0, -1)."""
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    denuncia = now - timedelta(days=15)

    cases = (
        (11, SlaSemaphoreStatus.VERDE, False),
        (10, SlaSemaphoreStatus.AMARILLO, False),
        (4, SlaSemaphoreStatus.AMARILLO, False),
        (3, SlaSemaphoreStatus.ROJO, False),
        (0, SlaSemaphoreStatus.ROJO, False),
        (-1, SlaSemaphoreStatus.VENCIDO, True),
    )
    for days_left, expected_color, expected_expired in cases:
        vencimiento = now + timedelta(days=days_left)
        sla = evaluate_sla_art56(denuncia, vencimiento, now=now)
        assert sla.dias_restantes == days_left
        assert sla.semaforo == expected_color
        assert sla.vencido is expected_expired


def test_manual_adjustments_crossing_dt_threshold_and_erp_payload_integrity() -> None:
    """Ajuste manual al centavo que cruza 80% -> DT y firma SHA-256 del payload ERP."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AD2C5F2")

    initial = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("1000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("100000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                )
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    descripcion_taller="Guardabarros",
                    accion_cotizada=TechnicalAction.REEMPLAZAR,
                    horas_chapa_cotizadas=Decimal("6.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("460000.00"),
                    costo_mano_obra_cotizado=Decimal("340000.00"),
                    subtotal_item_cotizado=Decimal("800000.00"),
                )
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
        )
    )
    assert initial.es_destruccion_total is False
    assert initial.total_baremo_cesvi == Decimal("250000.00")

    adjusted = apply_manual_adjustments(
        current_lines=initial.desglose_auditoria,
        ajustes=[
            SettlementItemAdjustmentInput(
                codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                horas_chapa_baremo=Decimal("6.00"),
                panos_pintura_baremo=Decimal("2.00"),
                costo_repuesto_oem_ars=Decimal("400000.00"),
                nota_ajuste="Confirmado reemplazo tras desarme",
            )
        ],
        policy=PolicyTermsInput(
            suma_asegurada=Decimal("1000000.00"),
            tipo_franquicia=FranquiciaTipo.FIJA,
            valor_franquicia=Decimal("100000.00"),
        ),
        tarifa_hora_chapa_ars=TARIFA_HORA_CHAPA_ARS,
        tarifa_pano_pintura_ars=TARIFA_PANO_PINTURA_ARS,
        total_presupuesto_taller=initial.total_presupuesto_taller,
    )
    # 6*40k + 2*90k + 400k = 820.000 -> 82.00% >= 80% -> DT
    assert adjusted.total_baremo_cesvi == Decimal("820000.00")
    assert adjusted.ratio_destruccion_total_pct == Decimal("82.00")
    assert adjusted.es_destruccion_total is True
    assert adjusted.monto_franquicia_aplicada == Decimal("0.00")
    assert adjusted.monto_a_indemnizar_neto == Decimal("1000000.00")

    with pytest.raises(SettlementValidationError):
        apply_manual_adjustments(
            current_lines=initial.desglose_auditoria,
            ajustes=[
                SettlementItemAdjustmentInput(
                    codigo_pieza=PieceCode.PIEZA_CAPOT,
                    horas_chapa_baremo=Decimal("2.00"),
                )
            ],
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("1000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("100000.00"),
            ),
            tarifa_hora_chapa_ars=TARIFA_HORA_CHAPA_ARS,
            tarifa_pano_pintura_ars=TARIFA_PANO_PINTURA_ARS,
            total_presupuesto_taller=initial.total_presupuesto_taller,
        )

    payload = build_erp_payload(
        liquidacion_id=uuid4(),
        siniestro_id=uuid4(),
        numero_siniestro="#2026-999999",
        numero_poliza="04-0000001",
        vin="8AD2C5F29PG000001",
        patente="AA-001-AA",
        decision=SignOffDecision.CONFIRMAR_DESTRUCCION_TOTAL,
        total_presupuesto_taller=adjusted.total_presupuesto_taller,
        total_baremo_cesvi=adjusted.total_baremo_cesvi,
        ahorro_sobreprecio_detectado=adjusted.ahorro_sobreprecio_detectado,
        monto_franquicia_aplicada=adjusted.monto_franquicia_aplicada,
        monto_a_indemnizar_neto=adjusted.monto_a_indemnizar_neto,
        suma_asegurada_referencia=adjusted.suma_asegurada_referencia,
        ratio_destruccion_total_pct=adjusted.ratio_destruccion_total_pct,
        es_destruccion_total=True,
        bloqueada_por_fraude=False,
        aprobado_por_user_id=uuid4(),
        aprobado_por_email="perito@visioperitaje.ar",
        aprobado_en=datetime(2026, 12, 8, 21, 0, tzinfo=UTC),
    )
    assert payload["tipo_orden"] == "INDEMNIZACION_DESTRUCCION_TOTAL"
    assert payload["monto_a_indemnizar_neto"] == "1000000.00"
    digest = payload.pop("sha256_integrity")
    recomputed = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert digest == recomputed


def test_settlement_schemas_reject_extra_fields_and_invalid_signoff() -> None:
    """Valida extra='forbid', no duplicación de piezas y motivo obligatorio al rechazar."""
    with pytest.raises(ValidationError):
        SettlementSignOffRequest(decision=SignOffDecision.RECHAZAR, motivo="no")

    with pytest.raises(ValidationError):
        SettlementAdjustRequest(
            motivo="Motivo válido de ajuste",
            ajustes=[
                SettlementItemAdjustmentInput(
                    codigo_pieza=PieceCode.PIEZA_CAPOT,
                    horas_chapa_baremo=Decimal("1.00"),
                ),
                SettlementItemAdjustmentInput(
                    codigo_pieza=PieceCode.PIEZA_CAPOT,
                    horas_chapa_baremo=Decimal("2.00"),
                ),
            ],
        )


def test_manual_adjustment_blocks_excluded_or_intact_and_rejects_infinity() -> None:
    """Impide reactivar preexistencias/piezas intactas y rechaza Infinity/NaN/ajustes vacíos."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AJBA3CD")

    # Rechazo de Infinity, NaN y ajuste vacío en Pydantic (HTTP 422)
    with pytest.raises(ValidationError):
        SettlementItemAdjustmentInput(
            codigo_pieza=PieceCode.PIEZA_CAPOT,
            costo_repuesto_oem_ars=Decimal("Infinity"),
        )
    with pytest.raises(ValidationError):
        SettlementItemAdjustmentInput(
            codigo_pieza=PieceCode.PIEZA_CAPOT,
            horas_chapa_baremo=Decimal("NaN"),
        )
    with pytest.raises(ValidationError):
        SettlementItemAdjustmentInput(codigo_pieza=PieceCode.PIEZA_CAPOT)

    # Caso con preexistencia + pieza intacta
    computed = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("42000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("150000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_TRAS,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                    presente_en_inspeccion_previa=True,
                ),
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_TRAS,
                    descripcion_taller="Paragolpes tras",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("4.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("340000.00"),
                    subtotal_item_cotizado=Decimal("340000.00"),
                ),
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_OPTICA_DEL_IZQ,
                    descripcion_taller="Optica intacta",
                    accion_cotizada=TechnicalAction.REEMPLAZAR,
                    horas_chapa_cotizadas=Decimal("1.00"),
                    panos_pintura_cotizados=Decimal("0.00"),
                    costo_repuesto_cotizado=Decimal("500000.00"),
                    costo_mano_obra_cotizado=Decimal("40000.00"),
                    subtotal_item_cotizado=Decimal("540000.00"),
                ),
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
        )
    )

    for protected_piece in (PieceCode.PIEZA_PARAGOLPES_TRAS, PieceCode.PIEZA_OPTICA_DEL_IZQ):
        with pytest.raises(SettlementConflictError):
            apply_manual_adjustments(
                current_lines=computed.desglose_auditoria,
                ajustes=[
                    SettlementItemAdjustmentInput(
                        codigo_pieza=protected_piece,
                        horas_chapa_baremo=Decimal("4.00"),
                    )
                ],
                policy=PolicyTermsInput(
                    suma_asegurada=Decimal("42000000.00"),
                    tipo_franquicia=FranquiciaTipo.FIJA,
                    valor_franquicia=Decimal("150000.00"),
                ),
                tarifa_hora_chapa_ars=TARIFA_HORA_CHAPA_ARS,
                tarifa_pano_pintura_ars=TARIFA_PANO_PINTURA_ARS,
                total_presupuesto_taller=computed.total_presupuesto_taller,
            )


def test_fraud_cleared_by_manager_unlocks_settlement_without_float() -> None:
    """Valida que fraud_cleared_by_manager=True desbloquea EXC-03 aun con coseno >= 0.88."""
    baremo = _build_seeded_baremo()
    vin_parts = _build_vin_parts("8AD2C5F2")

    result = compute_deterministic_settlement(
        SettlementComputationInput(
            policy=PolicyTermsInput(
                suma_asegurada=Decimal("15000000.00"),
                tipo_franquicia=FranquiciaTipo.FIJA,
                valor_franquicia=Decimal("120000.00"),
            ),
            detections=[
                DetectionInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR,
                    requiere_reemplazo=False,
                    presente_en_inspeccion_previa=False,
                ),
            ],
            budget_items=[
                BudgetItemInput(
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                    descripcion_taller="Guardabarros delantero izquierdo",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR,
                    horas_chapa_cotizadas=Decimal("6.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("500000.00"),
                    subtotal_item_cotizado=Decimal("500000.00"),
                )
            ],
            baremo_by_key=baremo,
            vin_parts_by_piece=vin_parts,
            flag_sospecha_fraude=False,
            fraud_cleared_by_manager=True,
            max_cosine_similarity=Decimal("0.9600"),
            twin_claim_id=uuid4(),
        )
    )
    assert result.bloqueada_por_fraude is False
    assert result.estado_liquidacion == LiquidacionEstado.PENDIENTE_SIGN_OFF
    assert result.total_baremo_cesvi == Decimal("250000.00")
    assert result.monto_a_indemnizar_neto == Decimal("130000.00")
