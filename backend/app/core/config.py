"""Configuración 12-Factor basada en Pydantic Settings."""

import json
import ssl
from decimal import Decimal
from functools import lru_cache
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_WEAK_SECRET_MARKERS = (
    "change_me",
    "dev-insecure",
    "dev_insecure",
    "placeholder",
    "secret_here",
)


class Settings(BaseSettings):
    """Configuración tipada del backend cargada desde variables de entorno."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- App / Runtime ---
    app_name: str = "VisioPeritaje IA"
    app_version: str = "0.1.0"
    app_env: str = "development"
    debug: bool = True
    log_level: str = "INFO"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    healthcheck_timeout_seconds: float = Field(default=2.5, gt=0.0)

    # --- Seguridad OWASP & JWT ---
    jwt_secret_key: str = "CHANGE_ME_GENERATE_WITH_OPENSSL_RAND_HEX_32"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60
    rate_limit_enabled: bool = True
    rate_limit_key_prefix: str = "visio:rl"
    rate_limit_trust_proxy_headers: bool = False
    rate_limit_ip_per_minute: int = Field(default=300, ge=1)
    rate_limit_login_per_minute: int = Field(default=120, ge=1)
    rate_limit_login_failures_per_minute: int = Field(default=10, ge=1)
    rate_limit_claims_per_hour: int = Field(default=20, ge=1)
    rate_limit_upload_per_minute: int = Field(default=30, ge=1)
    rate_limit_analyze_per_minute: int = Field(default=10, ge=1)

    # --- PostgreSQL 16 + pgvector ---
    database_url: str = "postgresql+asyncpg://visio:visio_dev_password@localhost:5432/visioperitaje"
    database_ssl_mode: str = ""
    database_statement_cache_size: int | None = None
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=10, ge=0, le=100)

    # --- Redis 7 ---
    redis_url: str = "redis://localhost:6379/0"

    # --- Storage S3 / MinIO / Local ---
    storage_backend: str = "s3"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_access_key: str = "visioadmin"
    s3_secret_key: str = "visioadmin123"
    s3_bucket_raw: str = "evidence-raw"
    s3_bucket_webp: str = "evidence-webp"
    s3_auto_create_buckets: bool = True
    local_storage_path: str = "./storage_local"

    # --- Pipeline Forense CPU & Antifraude pgvector ---
    max_upload_size_mb: int = 15
    forensics_laplacian_threshold: float = 100.0
    forensics_brightness_threshold: float = 30.0
    forensics_timeout_ms: int = Field(default=2500, gt=0)
    forensics_exif_max_distance_km: float = Field(default=50.0, gt=0.0)
    forensics_ela_alert_threshold: float = Field(default=25.0, gt=0.0)
    forensics_webp_size: int = Field(default=1024, gt=0)
    forensics_webp_quality: int = Field(default=85, ge=1, le=100)
    forensics_max_pixels: int = Field(default=40_000_000, gt=0)
    embedding_provider: str = "perceptual_768"
    fraud_cosine_threshold: float = 0.88

    # --- VLM Local-Ready & FinOps ---
    llm_backend: str = "mock"
    gemini_api_key: str = ""
    gemini_model_tier1: str = "gemini-3-flash-preview"
    gemini_model_tier2: str = "gemini-3-flash-preview"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5vl:7b"
    ollama_structured_outputs: bool = False
    ollama_num_ctx: int | None = None
    vlm_connect_timeout_ms: int = 2000
    vlm_read_timeout_ms: int = 6000
    vlm_max_cost_per_claim_usd: Decimal = Decimal("0.025")
    vlm_daily_budget_usd: Decimal = Decimal("5.00")
    vlm_circuit_breaker_failures: int = 5
    vlm_circuit_breaker_window_seconds: int = 30

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        """Exige secreto JWT robusto y CORS explícito cuando APP_ENV=production."""
        if self.app_env.strip().lower() == "production":
            secret = self.jwt_secret_key.strip()
            lowered = secret.lower()
            if (
                not secret
                or len(secret) < 32
                or any(marker in lowered for marker in _WEAK_SECRET_MARKERS)
            ):
                raise ValueError(
                    "JWT_SECRET_KEY debe tener al menos 32 caracteres seguros en produccion."
                )
            if "*" in self.cors_origins_list:
                raise ValueError(
                    "CORS_ORIGINS no puede incluir '*' en produccion con credenciales habilitadas."
                )
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        """Parsea CORS_ORIGINS desde CSV o lista JSON sin romper pydantic-settings."""
        raw = self.cors_origins.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    def async_database_url_and_connect_args(self) -> tuple[str, dict[str, Any]]:
        """Normaliza URL asyncpg y extrae parámetros SSL/PgBouncer para cloud Postgres."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]

        parsed = urlsplit(url)
        extracted_sslmode = ""
        extracted_pgbouncer = ""
        kept_params: list[tuple[str, str]] = []
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            lowered_key = key.strip().lower()
            if lowered_key == "sslmode":
                extracted_sslmode = value.strip().lower()
                continue
            if lowered_key == "channel_binding":
                continue
            if lowered_key == "pgbouncer":
                extracted_pgbouncer = value.strip().lower()
                continue
            kept_params.append((key, value))

        clean_url = urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                urlencode(kept_params, doseq=True),
                parsed.fragment,
            )
        )

        connect_args: dict[str, Any] = {}
        effective_ssl = (self.database_ssl_mode or extracted_sslmode or "").strip().lower()
        if effective_ssl in {"require", "prefer", "verify-ca"}:
            connect_args["ssl"] = "require"
        elif effective_ssl == "verify-full":
            connect_args["ssl"] = ssl.create_default_context()
        elif effective_ssl == "disable":
            connect_args["ssl"] = False

        hostname = (parsed.hostname or "").lower()
        if self.database_statement_cache_size is not None:
            connect_args["statement_cache_size"] = self.database_statement_cache_size
        elif (
            extracted_pgbouncer == "true"
            or parsed.port == 6543
            or "pooler" in hostname
        ):
            connect_args["statement_cache_size"] = 0

        return clean_url, connect_args

    @property
    def async_database_url(self) -> str:
        """Normaliza esquemas postgres:// y postgresql:// hacia postgresql+asyncpg://."""
        clean_url, _ = self.async_database_url_and_connect_args()
        return clean_url


@lru_cache
def get_settings() -> Settings:
    """Devuelve la instancia cacheada de Settings."""
    return Settings()
