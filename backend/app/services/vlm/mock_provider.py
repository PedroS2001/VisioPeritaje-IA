"""Adaptador VLM determinístico sin red externa para CI, pruebas y demos locales."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from app.core.config import Settings, get_settings
from app.models.enums import PhysicalSeverity, PieceCode, TechnicalAction, VlmModelTier
from app.schemas.vision import (
    PIECE_DISPLAY_NAMES,
    DetectedDamageItem,
    PreexistenceCheck,
    TokensUsage,
    VlmPerceptionOutput,
)
from app.services.vlm.base import (
    VLMAnalysisRequest,
    VLMProviderInterface,
    VLMProviderResult,
    quantize_usd,
    resolve_foto_id_for_piece,
)

_DEFAULT_MOCK_PIECES: tuple[PieceCode, ...] = (
    PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
    PieceCode.PIEZA_PARAGOLPES_DEL,
)

_MECHANICAL_PIT_KEYWORDS: tuple[str, ...] = (
    "falla de dirección",
    "falla de direccion",
    "caja de cambios",
    "cremallera",
    "tren delantero",
    "amortiguador",
    "motor no arranca",
)

_MOCK_PIECE_PROFILES: dict[
    PieceCode,
    tuple[PhysicalSeverity, TechnicalAction, bool, list[float], Decimal, str],
] = {
    PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: (
        PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.36, 0.22, 0.74, 0.54],
        Decimal("0.9410"),
        "Abolladura media sin pliegue del nervio estructural en guardabarros delantero izquierdo.",
    ),
    PieceCode.PIEZA_PARAGOLPES_DEL: (
        PhysicalSeverity.RAYON_SUPERFICIAL,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.54, 0.10, 0.88, 0.34],
        Decimal("0.9600"),
        "Rayón superficial con pérdida localizada de laca en paragolpes delantero.",
    ),
    PieceCode.PIEZA_CAPOT: (
        PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.24, 0.28, 0.52, 0.72],
        Decimal("0.9250"),
        "Deformación laminar moderada en borde frontal de capot.",
    ),
    PieceCode.PIEZA_OPTICA_DEL_IZQ: (
        PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        TechnicalAction.REEMPLAZAR,
        True,
        [0.38, 0.14, 0.56, 0.30],
        Decimal("0.9520"),
        "Fractura de policarbonato y soportes en óptica delantera izquierda.",
    ),
    PieceCode.PIEZA_OPTICA_DEL_DER: (
        PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        TechnicalAction.REEMPLAZAR,
        True,
        [0.38, 0.70, 0.56, 0.86],
        Decimal("0.9480"),
        "Rotura de carcasa y lente en óptica delantera derecha.",
    ),
    PieceCode.PIEZA_GUARDABARROS_DEL_DER: (
        PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.36, 0.48, 0.74, 0.80],
        Decimal("0.9180"),
        "Abolladura leve sin pliegue en guardabarros delantero derecho.",
    ),
    PieceCode.PIEZA_PUERTA_DEL_IZQ: (
        PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.32, 0.20, 0.76, 0.50],
        Decimal("0.9310"),
        "Impacto lateral medio en panel exterior de puerta delantera izquierda.",
    ),
    PieceCode.PIEZA_PUERTA_DEL_DER: (
        PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.32, 0.50, 0.76, 0.80],
        Decimal("0.9120"),
        "Marca por roce lateral en puerta delantera derecha.",
    ),
    PieceCode.PIEZA_PUERTA_TRAS_IZQ: (
        PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.30, 0.25, 0.72, 0.56],
        Decimal("0.9050"),
        "Abolladura leve en puerta trasera izquierda.",
    ),
    PieceCode.PIEZA_PUERTA_TRAS_DER: (
        PhysicalSeverity.RAYON_SUPERFICIAL,
        TechnicalAction.PULIR_Y_ABRILLANTAR,
        False,
        [0.30, 0.46, 0.72, 0.78],
        Decimal("0.9010"),
        "Rayón superficial de barniz en puerta trasera derecha.",
    ),
    PieceCode.PIEZA_PANEL_TRAS_IZQ: (
        PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.28, 0.12, 0.68, 0.44],
        Decimal("0.9190"),
        "Deformación media en guardabarros/panel lateral trasero izquierdo.",
    ),
    PieceCode.PIEZA_PARAGOLPES_TRAS: (
        PhysicalSeverity.RAYON_SUPERFICIAL,
        TechnicalAction.REPARAR_Y_PINTAR,
        False,
        [0.58, 0.16, 0.88, 0.84],
        Decimal("0.9340"),
        "Roce superficial en cobertura de paragolpes trasero.",
    ),
}

_MOCK_TIER1_COST = Decimal("0.001500")
_MOCK_TIER2_COST = Decimal("0.004000")


class MockVLMProvider(VLMProviderInterface):
    """Proveedor VLM determinístico para desarrollo, pruebas unitarias y CI."""

    model_name = "visio-mock-vlm-v1"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    @property
    def backend_name(self) -> str:
        """Identificador canónico del backend mock."""
        return "mock"

    def estimate_cost_usd(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        tier: Literal["TIER_1", "TIER_2"] | VlmModelTier = "TIER_1",
    ) -> Decimal:
        """Retorna el costo FinOps determinístico de referencia según Tier 1 o Tier 2."""
        if tier in ("TIER_2", VlmModelTier.TIER_2_PRO_V25):
            return quantize_usd(_MOCK_TIER2_COST)
        return quantize_usd(_MOCK_TIER1_COST)

    async def analyze_damage(self, request: VLMAnalysisRequest) -> VLMProviderResult:
        """Genera una percepción física determinística inmune a prompt injection."""
        raw_pieces = request.budget_piece_hints or _DEFAULT_MOCK_PIECES
        selected_pieces = tuple(dict.fromkeys(raw_pieces))
        preexisting_set = set(request.onboarding_preexisting_pieces)
        photo_specs = tuple((img.foto_id, img.angulo) for img in request.images)

        detected_damages: list[DetectedDamageItem] = []
        for piece in selected_pieces:
            severity, action, requires_replacement, bbox, confidence, notes = (
                _MOCK_PIECE_PROFILES[piece]
            )
            detected_damages.append(
                DetectedDamageItem(
                    piece_id=piece,
                    display_name=PIECE_DISPLAY_NAMES[piece],
                    physical_severity=severity,
                    technical_action_prescribed=action,
                    requires_piece_replacement=requires_replacement,
                    bounding_box_normalized=list(bbox),
                    preexistence_check=PreexistenceCheck(
                        present_in_onboarding_photos=piece in preexisting_set
                    ),
                    confidence=confidence,
                    foto_siniestro_id=resolve_foto_id_for_piece(piece, photo_specs),
                    physical_notes=notes,
                )
            )

        relato_lower = request.relato_lower_hints.lower()
        requires_pit = any(keyword in relato_lower for keyword in _MECHANICAL_PIT_KEYWORDS)

        perception = VlmPerceptionOutput(
            detected_damages=detected_damages,
            requires_mechanical_pit_inspection=requires_pit,
            perception_notes=(
                "Evaluación determinística MockVLMProvider (solo percepción física, sin montos)."
            ),
        )

        prompt_tokens = max(
            120,
            len(request.prompt_bundle.user_prompt) // 4 + len(request.images) * 256,
        )
        completion_tokens = 96 + len(detected_damages) * 84
        tokens_usage = TokensUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )
        estimated_cost = self.estimate_cost_usd(
            prompt_tokens,
            completion_tokens,
            tier=request.tier,
        )

        raw_response = {
            "provider": self.backend_name,
            "model": self.model_name,
            "tier_requested": request.tier,
            "perception": perception.model_dump(mode="json"),
        }

        return VLMProviderResult(
            perception=perception,
            vlm_backend=self.backend_name,
            vlm_model_tier=VlmModelTier.MOCK,
            vlm_model_name=self.model_name,
            latency_ms=12,
            tokens_usage=tokens_usage,
            estimated_cost_usd=estimated_cost,
            raw_response=raw_response,
        )
