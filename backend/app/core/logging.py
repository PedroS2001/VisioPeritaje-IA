"""Logging JSON estructurado con trazabilidad request_id y máscara PII (Ley 25.326)."""

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CBU_RE = re.compile(r"\b\d{22}\b")
_CUIT_RE = re.compile(
    r"(?:\b(?:cuit|cuil)[:.\s-]*\d{2}-?\d{7,8}-?\d\b|"
    r"\b\d{2}-\d{7,8}-\d\b|"
    r"\b(?:20|23|24|27|30|33|34)\d{9}\b)",
    re.IGNORECASE,
)
_DNI_RE = re.compile(
    r"\b(?:dni|documento|doc\.?)(?:\s*n[°ºo]\.?)?[:.\s-]*(?:\d{1,2}\.\d{3}\.\d{3}|\d{7,8})\b",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?:"
    r"\b(?:tel(?:[eé]fono)?|cel(?:ular)?|whatsapp|wsp)(?:\s*[:.]\s*|\s+)\+?\d[\d\s\-()]{6,16}\d"
    r"|\+54[\d\s\-()]{7,15}\d"
    r"|(?<!\d)(?:\(?0\d{2,4}\)?[\s-]?)(?:15[\s-]?)?\d{3,4}[\s-]?\d{4}\b"
    r"|\b15[\s-]\d{4}[\s-]?\d{4}\b"
    r")",
    re.IGNORECASE,
)
_BEARER_TOKEN_RE = re.compile(
    r"\bBearer\s+[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
    re.IGNORECASE,
)
_API_KEY_RE = re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{30,}|sk-[A-Za-z0-9]{20,})\b")
_THIRD_PARTY_PLATE_RE = re.compile(
    r"(\b(?:tercer[oa]s?|otro\s+veh[íi]culo|contrari[oa]|embistente|testigo)\b"
    r"[^.\n]{0,60}?\b(?:patente|dominio)\s*[:#-]?\s*)"
    r"([A-Z]{2}[-\s]?\d{3}[-\s]?[A-Z]{2}|[A-Z]{3}[-\s]?\d{3})\b",
    re.IGNORECASE,
)

_STRUCTURED_FIELDS = (
    "method",
    "path",
    "status_code",
    "latency_ms",
    "client_ip",
    "error_code",
    "event",
    "claim_id",
    "settlement_id",
    "audit_log_id",
    "decision",
    "estado_liquidacion",
    "estado_siniestro",
    "rate_limit_scope",
    "retry_after_seconds",
    "rate_limit_backend",
)


def get_request_id() -> str:
    """Obtiene el request_id activo en el contexto asíncrono actual."""
    return request_id_ctx.get()


def set_request_id(request_id: str) -> None:
    """Asigna el request_id en el contexto asíncrono actual."""
    request_id_ctx.set(request_id)


def mask_pii(value: str) -> str:
    """Enmascara datos personales identificables y credenciales en texto (Ley 25.326)."""
    masked = _BEARER_TOKEN_RE.sub("Bearer [REDACTED_TOKEN]", value)
    masked = _API_KEY_RE.sub("[REDACTED_API_KEY]", masked)
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", masked)
    masked = _CBU_RE.sub("[REDACTED_CBU]", masked)
    masked = _CUIT_RE.sub("[REDACTED_CUIT]", masked)
    masked = _DNI_RE.sub("[REDACTED_DNI]", masked)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    masked = _THIRD_PARTY_PLATE_RE.sub(r"\1[REDACTED_PLATE]", masked)
    return masked


def mask_pii_value(value: Any) -> Any:
    """Enmascara PII de forma recursiva en strings, diccionarios, listas y tuplas."""
    if isinstance(value, str):
        return mask_pii(value)
    if isinstance(value, list):
        return [mask_pii_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(mask_pii_value(item) for item in value)
    if isinstance(value, dict):
        return {key: mask_pii_value(val) for key, val in value.items()}
    return value


class JsonFormatter(logging.Formatter):
    """Formateador de logs en una sola línea JSON por evento."""

    def format(self, record: logging.LogRecord) -> str:
        """Serializa el LogRecord a JSON con timestamp UTC, request_id y máscara PII."""
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": mask_pii(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or get_request_id(),
        }

        for field in _STRUCTURED_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = mask_pii_value(value)

        if record.exc_info:
            exc_type = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            payload["exception_type"] = exc_type

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_level: str = "INFO") -> None:
    """Configura logging JSON estructurado en stdout sin duplicar handlers de Uvicorn."""
    level = getattr(logging, log_level.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(level)
    root_logger.addHandler(handler)

    for logger_name in ("uvicorn", "uvicorn.error"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.setLevel(level)
        uv_logger.propagate = True

    access_logger = logging.getLogger("uvicorn.access")
    access_logger.handlers.clear()
    access_logger.propagate = False
