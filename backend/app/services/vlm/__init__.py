"""Servicios del plano de inferencia VLM (sanitización OWASP LLM01 y adaptadores Strategy)."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.services.vlm.base import (
    VLMAnalysisRequest,
    VLMAuthError,
    VLMConfigurationError,
    VLMConnectionError,
    VLMImageInput,
    VLMInvalidResponseError,
    VLMPermanentError,
    VLMProviderError,
    VLMProviderInterface,
    VLMProviderResult,
    VLMRateLimitError,
    VLMTimeoutError,
    VLMTransientError,
    VLMUpstreamServerError,
    build_vlm_http_timeout,
    extract_json_object,
    map_http_status_error,
    parse_vlm_perception,
    post_vlm_json,
    quantize_usd,
)
from app.services.vlm.gemini_provider import GeminiVLMProvider
from app.services.vlm.mock_provider import MockVLMProvider
from app.services.vlm.ollama_provider import OllamaLocalVLMProvider
from app.services.vlm.orchestrator import (
    DLQ_VLM_FAILED_KEY,
    FinOpsBudgetStatus,
    FinOpsBudgetTracker,
    RedisCircuitBreaker,
    VLMOrchestrator,
    WaitExponentialFullJitter,
    create_vlm_orchestrator,
    get_vlm_orchestrator,
    wait_exponential_full_jitter,
)
from app.services.vlm.sanitizer import (
    SYSTEM_PROMPT_PERITAJE_VISUAL,
    SanitizationResult,
    SanitizedPromptBundle,
    build_sanitized_vlm_prompt,
    sanitize_untrusted_text,
)


def create_vlm_provider(
    settings: Settings | None = None,
    *,
    backend_override: str | None = None,
) -> VLMProviderInterface:
    """Fábrica Strategy que conmuta proveedor VLM exclusivamente según LLM_BACKEND."""
    effective_settings = settings or get_settings()
    raw_backend = (
        backend_override if backend_override is not None else effective_settings.llm_backend
    )
    backend = raw_backend.strip().lower()

    if backend == "gemini":
        return GeminiVLMProvider(settings=effective_settings)
    if backend == "local_ollama":
        return OllamaLocalVLMProvider(settings=effective_settings)
    if backend == "mock":
        return MockVLMProvider(settings=effective_settings)

    raise VLMConfigurationError(
        f"Backend VLM no soportado en LLM_BACKEND: {raw_backend!r}. "
        "Valores válidos: 'gemini', 'local_ollama', 'mock'."
    )


__all__ = [
    "DLQ_VLM_FAILED_KEY",
    "FinOpsBudgetStatus",
    "FinOpsBudgetTracker",
    "GeminiVLMProvider",
    "MockVLMProvider",
    "OllamaLocalVLMProvider",
    "RedisCircuitBreaker",
    "SYSTEM_PROMPT_PERITAJE_VISUAL",
    "SanitizationResult",
    "SanitizedPromptBundle",
    "VLMAnalysisRequest",
    "VLMAuthError",
    "VLMConfigurationError",
    "VLMConnectionError",
    "VLMImageInput",
    "VLMInvalidResponseError",
    "VLMOrchestrator",
    "VLMPermanentError",
    "VLMProviderError",
    "VLMProviderInterface",
    "VLMProviderResult",
    "VLMRateLimitError",
    "VLMTimeoutError",
    "VLMTransientError",
    "VLMUpstreamServerError",
    "WaitExponentialFullJitter",
    "build_sanitized_vlm_prompt",
    "build_vlm_http_timeout",
    "create_vlm_orchestrator",
    "create_vlm_provider",
    "extract_json_object",
    "get_vlm_orchestrator",
    "map_http_status_error",
    "parse_vlm_perception",
    "post_vlm_json",
    "quantize_usd",
    "sanitize_untrusted_text",
    "wait_exponential_full_jitter",
]
