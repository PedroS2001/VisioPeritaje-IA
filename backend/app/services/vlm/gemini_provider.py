"""Adaptador VLM para Google Gemini (REST v1beta con Structured Outputs)."""

from __future__ import annotations

import base64
import copy
import time
from decimal import Decimal
from typing import Any, Literal

import httpx

from app.core.config import Settings, get_settings
from app.models.enums import PhysicalSeverity, PieceCode, TechnicalAction, VlmModelTier
from app.schemas.vision import TokensUsage
from app.services.vlm.base import (
    VLMAnalysisRequest,
    VLMConfigurationError,
    VLMInvalidResponseError,
    VLMProviderInterface,
    VLMProviderResult,
    map_http_status_error,
    parse_vlm_perception,
    post_vlm_json,
    quantize_usd,
)

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_ONE_MILLION = Decimal("1000000")

_GEMINI_PRICING_PER_1M: dict[VlmModelTier, tuple[Decimal, Decimal]] = {
    VlmModelTier.TIER_1_FLASH_V25: (Decimal("0.30"), Decimal("2.50")),
    VlmModelTier.TIER_2_PRO_V25: (Decimal("1.25"), Decimal("10.00")),
}


def _resolve_pricing_per_1m(
    model_name: str,
    model_tier: VlmModelTier,
) -> tuple[Decimal, Decimal]:
    """Determina tarifas por 1M tokens según el nombre real del modelo Gemini."""
    lowered = model_name.lower()
    if "lite" in lowered:
        return (Decimal("0.10"), Decimal("0.40"))
    if "pro" in lowered:
        return (Decimal("1.25"), Decimal("10.00"))
    if "flash" in lowered:
        return (Decimal("0.30"), Decimal("2.50"))
    return _GEMINI_PRICING_PER_1M[model_tier]

_GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "detected_damages": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "piece_id": {
                        "type": "STRING",
                        "enum": [member.value for member in PieceCode],
                    },
                    "display_name": {"type": "STRING"},
                    "physical_severity": {
                        "type": "STRING",
                        "enum": [member.value for member in PhysicalSeverity],
                    },
                    "technical_action_prescribed": {
                        "type": "STRING",
                        "enum": [member.value for member in TechnicalAction],
                    },
                    "requires_piece_replacement": {"type": "BOOLEAN"},
                    "bounding_box_normalized": {
                        "type": "ARRAY",
                        "items": {"type": "NUMBER"},
                    },
                    "preexistence_check": {
                        "type": "OBJECT",
                        "properties": {
                            "present_in_onboarding_photos": {"type": "BOOLEAN"},
                        },
                        "required": ["present_in_onboarding_photos"],
                    },
                    "confidence": {"type": "NUMBER"},
                    "foto_siniestro_id": {"type": "STRING"},
                    "physical_notes": {"type": "STRING"},
                },
                "required": [
                    "piece_id",
                    "display_name",
                    "physical_severity",
                    "technical_action_prescribed",
                    "requires_piece_replacement",
                    "bounding_box_normalized",
                    "preexistence_check",
                ],
            },
        },
        "requires_mechanical_pit_inspection": {"type": "BOOLEAN"},
        "perception_notes": {"type": "STRING"},
    },
    "required": ["detected_damages", "requires_mechanical_pit_inspection"],
}


class GeminiVLMProvider(VLMProviderInterface):
    """Proveedor VLM cloud usando Google Gemini.

    Usa ``gemini-3.5-flash`` en Tier 1 y ``gemini-3.5-flash-lite`` en Tier 2 por defecto.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._api_key = self._settings.gemini_api_key.strip()
        self._http_client = http_client
        self._transport = transport

    @property
    def backend_name(self) -> str:
        """Identificador canónico del backend Gemini."""
        return "gemini"

    def _resolve_model(
        self,
        tier: Literal["TIER_1", "TIER_2"] | VlmModelTier,
    ) -> tuple[str, VlmModelTier]:
        if tier in ("TIER_2", VlmModelTier.TIER_2_PRO_V25):
            return self._settings.gemini_model_tier2, VlmModelTier.TIER_2_PRO_V25
        return self._settings.gemini_model_tier1, VlmModelTier.TIER_1_FLASH_V25

    def estimate_cost_usd(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        tier: Literal["TIER_1", "TIER_2"] | VlmModelTier = "TIER_1",
    ) -> Decimal:
        """Calcula el costo FinOps en USD según el modelo Gemini efectivo."""
        model_name, model_tier = self._resolve_model(tier)
        input_rate, output_rate = _resolve_pricing_per_1m(model_name, model_tier)
        raw_cost = (
            Decimal(max(0, prompt_tokens)) * input_rate
            + Decimal(max(0, completion_tokens)) * output_rate
        ) / _ONE_MILLION
        return quantize_usd(raw_cost)

    def _build_generation_config(
        self,
        request: VLMAnalysisRequest,
        model_name: str,
    ) -> dict[str, Any]:
        """Construye generationConfig compatible con Gemini 2.5 y 3.5+."""
        config: dict[str, Any] = {
            "temperature": 0.0,
            "maxOutputTokens": 2048,
            "responseMimeType": "application/json",
            "responseSchema": self._build_response_schema(request),
        }
        if "2.5" in model_name.lower():
            config["thinkingConfig"] = {"thinkingBudget": 0}
        return config

    def _build_response_schema(self, request: VLMAnalysisRequest) -> dict[str, Any]:
        schema = copy.deepcopy(_GEMINI_RESPONSE_SCHEMA)
        valid_foto_ids = list(
            dict.fromkeys(
                str(img.foto_id) for img in request.images if img.foto_id is not None
            )
        )
        if valid_foto_ids:
            items_schema = schema["properties"]["detected_damages"]["items"]
            items_schema["properties"]["foto_siniestro_id"] = {
                "type": "STRING",
                "enum": valid_foto_ids,
            }
            if "foto_siniestro_id" not in items_schema["required"]:
                items_schema["required"].append("foto_siniestro_id")
        return schema

    def _build_payload(
        self,
        request: VLMAnalysisRequest,
        *,
        model_name: str,
    ) -> dict[str, Any]:
        parts: list[dict[str, Any]] = [{"text": request.prompt_bundle.user_prompt}]
        total_images = len(request.images)
        for idx, image in enumerate(request.images, start=1):
            foto_label = str(image.foto_id) if image.foto_id is not None else f"imagen_{idx}"
            parts.append(
                {
                    "text": (
                        f"[Fotografía {idx} de {total_images} | "
                        f"foto_siniestro_id: {foto_label} | angulo: {image.angulo}]"
                    )
                }
            )
            parts.append(
                {
                    "inlineData": {
                        "mimeType": image.mime_type,
                        "data": base64.b64encode(image.webp_bytes).decode("ascii"),
                    }
                }
            )

        return {
            "systemInstruction": {
                "parts": [{"text": request.prompt_bundle.system_prompt}],
            },
            "contents": [
                {
                    "role": "user",
                    "parts": parts,
                }
            ],
            "generationConfig": self._build_generation_config(request, model_name),
        }

    def _extract_candidate_text(self, data: dict[str, Any]) -> str:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise VLMInvalidResponseError("Gemini no devolvió candidatos en la respuesta.")

        first = candidates[0]
        if not isinstance(first, dict):
            raise VLMInvalidResponseError("El primer candidato de Gemini no es un objeto válido.")

        content = first.get("content")
        if not isinstance(content, dict):
            raise VLMInvalidResponseError("Falta el bloque content en la respuesta de Gemini.")

        parts = content.get("parts")
        if not isinstance(parts, list) or not parts:
            raise VLMInvalidResponseError("Falta la lista parts en la respuesta de Gemini.")

        texts = [
            part["text"]
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        if not texts:
            raise VLMInvalidResponseError("Gemini no devolvió contenido textual en parts.")
        return "\n".join(texts)

    def _extract_tokens_usage(self, data: dict[str, Any]) -> TokensUsage:
        usage = data.get("usageMetadata")
        if usage is None:
            usage = {}
        if not isinstance(usage, dict):
            raise VLMInvalidResponseError("usageMetadata en Gemini tiene formato inválido.")

        try:
            prompt_tokens = max(0, int(usage.get("promptTokenCount") or 0))
            candidates_tokens = max(0, int(usage.get("candidatesTokenCount") or 0))
            thoughts_tokens = max(0, int(usage.get("thoughtsTokenCount") or 0))
            reported_total = max(0, int(usage.get("totalTokenCount") or 0))
        except (TypeError, ValueError) as exc:
            raise VLMInvalidResponseError(
                "Contadores de usageMetadata de Gemini no son enteros válidos."
            ) from exc

        completion_tokens = candidates_tokens + thoughts_tokens
        total_tokens = max(reported_total, prompt_tokens + completion_tokens)
        return TokensUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    async def analyze_damage(self, request: VLMAnalysisRequest) -> VLMProviderResult:
        """Invoca Gemini generateContent con esquema JSON estricto y cero montos."""
        if not self._api_key:
            raise VLMConfigurationError(
                "GEMINI_API_KEY no está configurada para el backend 'gemini'."
            )

        model_name, model_tier = self._resolve_model(request.tier)
        url = f"{_GEMINI_BASE_URL}/{model_name}:generateContent"
        headers = {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        payload = self._build_payload(request, model_name=model_name)

        started = time.perf_counter()
        response = await post_vlm_json(
            url,
            payload=payload,
            headers=headers,
            settings=self._settings,
            backend=self.backend_name,
            http_client=self._http_client,
            transport=self._transport,
        )
        latency_ms = max(0, round((time.perf_counter() - started) * 1000))

        if response.status_code >= 400:
            raise map_http_status_error(response, backend=self.backend_name)

        try:
            raw_json = response.json()
        except ValueError as exc:
            raise VLMInvalidResponseError("Gemini devolvió un cuerpo HTTP que no es JSON.") from exc

        if not isinstance(raw_json, dict):
            raise VLMInvalidResponseError("La respuesta JSON de Gemini debe ser un objeto.")

        candidate_text = self._extract_candidate_text(raw_json)
        perception = parse_vlm_perception(candidate_text, images=request.images)
        tokens_usage = self._extract_tokens_usage(raw_json)
        estimated_cost = self.estimate_cost_usd(
            tokens_usage.prompt_tokens,
            tokens_usage.completion_tokens,
            tier=model_tier,
        )

        return VLMProviderResult(
            perception=perception,
            vlm_backend=self.backend_name,
            vlm_model_tier=model_tier,
            vlm_model_name=model_name,
            latency_ms=latency_ms,
            tokens_usage=tokens_usage,
            estimated_cost_usd=estimated_cost,
            raw_response=raw_json,
        )
