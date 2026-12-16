"""Adaptador VLM para modelos locales vía Ollama (/api/chat) a costo USD 0."""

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
    VLMInvalidResponseError,
    VLMProviderInterface,
    VLMProviderResult,
    format_photo_manifest,
    map_http_status_error,
    parse_vlm_perception,
    post_vlm_json,
)

_ZERO_USD = Decimal("0.000000")

_OLLAMA_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "detected_damages": {
            "type": "array",
            "maxItems": 30,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "piece_id": {
                        "type": "string",
                        "enum": [member.value for member in PieceCode],
                    },
                    "display_name": {"type": "string"},
                    "physical_severity": {
                        "type": "string",
                        "enum": [member.value for member in PhysicalSeverity],
                    },
                    "technical_action_prescribed": {
                        "type": "string",
                        "enum": [member.value for member in TechnicalAction],
                    },
                    "requires_piece_replacement": {"type": "boolean"},
                    "bounding_box_normalized": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 4,
                        "maxItems": 4,
                    },
                    "preexistence_check": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "present_in_onboarding_photos": {"type": "boolean"},
                        },
                        "required": ["present_in_onboarding_photos"],
                    },
                    "confidence": {"type": ["number", "null"]},
                    "foto_siniestro_id": {"type": ["string", "null"]},
                    "physical_notes": {"type": ["string", "null"]},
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
        "requires_mechanical_pit_inspection": {"type": "boolean"},
        "perception_notes": {"type": ["string", "null"]},
    },
    "required": ["detected_damages", "requires_mechanical_pit_inspection"],
}


class OllamaLocalVLMProvider(VLMProviderInterface):
    """Proveedor VLM local on-premise usando Ollama REST /api/chat."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._http_client = http_client
        self._transport = transport

    @property
    def backend_name(self) -> str:
        """Identificador canónico del backend Ollama local."""
        return "local_ollama"

    def estimate_cost_usd(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        tier: Literal["TIER_1", "TIER_2"] | VlmModelTier = "TIER_1",
    ) -> Decimal:
        """El costo por token en inferencia local on-premise es USD 0.000000."""
        return _ZERO_USD

    def _build_format_spec(self, request: VLMAnalysisRequest) -> str | dict[str, Any]:
        if not self._settings.ollama_structured_outputs:
            return "json"

        schema = copy.deepcopy(_OLLAMA_RESPONSE_SCHEMA)
        valid_foto_ids = list(
            dict.fromkeys(
                str(img.foto_id) for img in request.images if img.foto_id is not None
            )
        )
        if valid_foto_ids:
            items_schema = schema["properties"]["detected_damages"]["items"]
            items_schema["properties"]["foto_siniestro_id"] = {
                "type": "string",
                "enum": valid_foto_ids,
            }
            if "foto_siniestro_id" not in items_schema["required"]:
                items_schema["required"].append("foto_siniestro_id")
        return schema

    def _build_payload(self, request: VLMAnalysisRequest) -> dict[str, Any]:
        content = request.prompt_bundle.user_prompt
        if request.images and any(
            img.foto_id is not None and str(img.foto_id) not in content
            for img in request.images
        ):
            manifest = format_photo_manifest(request.images)
            if manifest:
                content = (
                    f"{content}\n\n"
                    "Manifiesto de fotografías adjuntas (en orden exacto de envío; asigna en "
                    "foto_siniestro_id el UUID exacto de la fotografía donde sea visible cada "
                    f"daño):\n{manifest}"
                )

        user_message: dict[str, Any] = {
            "role": "user",
            "content": content,
        }
        if request.images:
            user_message["images"] = [
                base64.b64encode(image.webp_bytes).decode("ascii")
                for image in request.images
            ]

        options: dict[str, Any] = {"temperature": 0.0, "num_predict": 2048}
        if self._settings.ollama_num_ctx is not None:
            options["num_ctx"] = self._settings.ollama_num_ctx

        return {
            "model": self._settings.ollama_model,
            "stream": False,
            "format": self._build_format_spec(request),
            "options": options,
            "messages": [
                {"role": "system", "content": request.prompt_bundle.system_prompt},
                user_message,
            ],
        }

    def _extract_tokens_usage(self, data: dict[str, Any]) -> TokensUsage:
        try:
            prompt_tokens = max(0, int(data.get("prompt_eval_count") or 0))
            completion_tokens = max(0, int(data.get("eval_count") or 0))
        except (TypeError, ValueError) as exc:
            raise VLMInvalidResponseError(
                "Contadores de tokens en respuesta Ollama no son enteros válidos."
            ) from exc

        return TokensUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )

    async def analyze_damage(self, request: VLMAnalysisRequest) -> VLMProviderResult:
        """Ejecuta inferencia multimodal contra Ollama /api/chat y valida JSON estricto."""
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        headers = {"Content-Type": "application/json"}
        payload = self._build_payload(request)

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
            raise VLMInvalidResponseError(
                "Ollama devolvió un cuerpo HTTP que no es JSON."
            ) from exc

        if not isinstance(raw_json, dict):
            raise VLMInvalidResponseError("La respuesta JSON de Ollama debe ser un objeto.")

        message = raw_json.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise VLMInvalidResponseError(
                "Falta message.content textual en la respuesta de Ollama."
            )

        perception = parse_vlm_perception(message["content"], images=request.images)
        tokens_usage = self._extract_tokens_usage(raw_json)
        model_name = str(raw_json.get("model") or self._settings.ollama_model).strip()
        if not model_name:
            model_name = self._settings.ollama_model

        return VLMProviderResult(
            perception=perception,
            vlm_backend=self.backend_name,
            vlm_model_tier=VlmModelTier.LOCAL_OLLAMA,
            vlm_model_name=model_name,
            latency_ms=latency_ms,
            tokens_usage=tokens_usage,
            estimated_cost_usd=_ZERO_USD,
            raw_response=raw_json,
        )
