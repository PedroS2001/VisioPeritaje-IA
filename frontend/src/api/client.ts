import type {
  ApiErrorEnvelope,
  HealthCheckResponse,
  HealthProbeResult,
} from "../types/domain";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

const DEFAULT_TIMEOUT_MS = 5000;

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly isAborted: boolean;

  constructor(
    message: string,
    options: {
      status?: number;
      code?: string;
      requestId?: string | null;
      isAborted?: boolean;
    } = {},
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = options.status ?? 0;
    this.code = options.code ?? "API_ERROR";
    this.requestId = options.requestId ?? null;
    this.isAborted = options.isAborted ?? false;
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, "signal"> {
  signal?: AbortSignal;
  timeoutMs?: number;
}

export interface ApiFetchResponse<T> {
  data: T;
  status: number;
  requestId: string | null;
  latencyMs: number;
}

function isAbortError(error: unknown): boolean {
  return (
    error instanceof DOMException && error.name === "AbortError"
  ) || (error instanceof Error && error.name === "AbortError");
}

function isApiErrorEnvelope(value: unknown): value is ApiErrorEnvelope {
  if (typeof value !== "object" || value === null || !("error" in value)) {
    return false;
  }
  const err = (value as { error: unknown }).error;
  return (
    typeof err === "object" &&
    err !== null &&
    "code" in err &&
    "message" in err
  );
}

function isHealthCheckPayload(value: unknown): value is HealthCheckResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    (candidate.status === "ok" || candidate.status === "degraded") &&
    typeof candidate.postgres === "boolean" &&
    typeof candidate.postgres_pgvector === "boolean" &&
    typeof candidate.redis === "boolean"
  );
}

function buildCombinedSignal(
  externalSignal: AbortSignal | undefined,
  timeoutMs: number,
): {
  signal: AbortSignal;
  didTimeout: () => boolean;
  cleanup: () => void;
} {
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const timerId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  return {
    signal: controller.signal,
    didTimeout: () => timedOut,
    cleanup: () => {
      window.clearTimeout(timerId);
      if (externalSignal) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
    },
  };
}

export async function apiFetch<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<ApiFetchResponse<T>> {
  const { signal: externalSignal, timeoutMs = DEFAULT_TIMEOUT_MS, headers, ...init } = options;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;
  const combined = buildCombinedSignal(externalSignal, timeoutMs);
  const start = performance.now();

  try {
    const response = await fetch(url, {
      ...init,
      signal: combined.signal,
      headers: {
        Accept: "application/json",
        ...headers,
      },
    });

    const latencyMs = Math.round(performance.now() - start);
    const requestId = response.headers.get("X-Request-ID");
    let parsedBody: unknown = null;

    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      try {
        parsedBody = await response.json();
      } catch {
        parsedBody = null;
      }
    }

    if (!response.ok) {
      if (isApiErrorEnvelope(parsedBody)) {
        throw new ApiClientError(parsedBody.error.message, {
          status: response.status,
          code: parsedBody.error.code,
          requestId: parsedBody.error.request_id ?? requestId,
        });
      }
      throw new ApiClientError(
        `El servicio respondió con estado HTTP ${response.status}.`,
        {
          status: response.status,
          code: `HTTP_${response.status}`,
          requestId,
        },
      );
    }

    return {
      data: parsedBody as T,
      status: response.status,
      requestId,
      latencyMs,
    };
  } catch (error) {
    if (error instanceof ApiClientError) {
      throw error;
    }
    if (isAbortError(error)) {
      if (combined.didTimeout()) {
        throw new ApiClientError(
          "La consulta al servidor excedió el tiempo de espera. Verifique que el backend esté activo e intente nuevamente.",
          {
            code: "REQUEST_TIMEOUT",
            isAborted: false,
          },
        );
      }
      throw new ApiClientError("Verificación cancelada por el usuario.", {
        code: "REQUEST_ABORTED",
        isAborted: true,
      });
    }
    throw new ApiClientError(
      "No se pudo conectar con la API de peritaje. Verifique que el backend esté ejecutándose y la configuración de red/CORS.",
      {
        code: "NETWORK_ERROR",
      },
    );
  } finally {
    combined.cleanup();
  }
}

export async function checkApiHealth(
  signal?: AbortSignal,
): Promise<HealthProbeResult> {
  const combined = buildCombinedSignal(signal, DEFAULT_TIMEOUT_MS);
  const start = performance.now();

  try {
    const response = await fetch(`${API_BASE_URL}/v1/health`, {
      method: "GET",
      signal: combined.signal,
      headers: {
        Accept: "application/json",
      },
    });

    const latencyMs = Math.round(performance.now() - start);
    const requestId = response.headers.get("X-Request-ID");

    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }

    if (isHealthCheckPayload(payload)) {
      return {
        data: payload,
        httpStatus: response.status,
        requestId,
        latencyMs,
      };
    }

    if (isApiErrorEnvelope(payload)) {
      throw new ApiClientError(payload.error.message, {
        status: response.status,
        code: payload.error.code,
        requestId: payload.error.request_id ?? requestId,
      });
    }

    throw new ApiClientError(
      `Respuesta inesperada del endpoint de salud (HTTP ${response.status}).`,
      {
        status: response.status,
        code: `HTTP_${response.status}`,
        requestId,
      },
    );
  } catch (error) {
    if (error instanceof ApiClientError) {
      throw error;
    }
    if (isAbortError(error)) {
      if (combined.didTimeout()) {
        throw new ApiClientError(
          "El chequeo de salud superó los 5 segundos sin respuesta del servidor.",
          {
            code: "REQUEST_TIMEOUT",
            isAborted: false,
          },
        );
      }
      throw new ApiClientError("Chequeo de conectividad cancelado por el usuario.", {
        code: "REQUEST_ABORTED",
        isAborted: true,
      });
    }
    throw new ApiClientError(
      "No fue posible comunicarse con GET /v1/health. Confirme que el backend FastAPI esté activo en el puerto configurado.",
      {
        code: "NETWORK_ERROR",
      },
    );
  } finally {
    combined.cleanup();
  }
}
