/** Contrato de respuesta de GET /v1/health espejado de backend/app/api/v1/health.py */
export interface HealthCheckResponse {
  status: "ok" | "degraded";
  service: string;
  environment: string;
  version: string;
  postgres: boolean;
  postgres_pgvector: boolean;
  pgvector_extension_installed: boolean;
  pgvector_extension_available: boolean;
  redis: boolean;
  llm_backend: string;
  timestamp_utc: string;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id?: string;
  details?: unknown;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface HealthProbeResult {
  data: HealthCheckResponse;
  httpStatus: number;
  requestId: string | null;
  latencyMs: number;
}
