import type {
  AdminUserCreateRequest,
  AdminUserListResponse,
  AdminUserResponse,
  AdminUserUpdateRequest,
  AnalyzeDamageRequest,
  AnguloFoto,
  ApiErrorEnvelope,
  AuthenticatedUserResponse,
  BaremoBulkTariffUpdateRequest,
  BaremoBulkTariffUpdateResponse,
  BaremoExcelImportResponse,
  BaremoRuleCreateRequest,
  BaremoRuleListResponse,
  BaremoRuleResponse,
  BaremoRuleUpdateRequest,
  ClaimAuditLogListResponse,
  ClaimBudgetCreateRequest,
  ClaimBudgetResponse,
  ClaimCreateRequest,
  ClaimDetailResponse,
  ClaimListResponse,
  DlqListResponse,
  DlqRetryResponse,
  EvidenceUploadPackResponse,
  FinOpsAnalyticsResponse,
  FraudClearRequest,
  FraudRejectRequest,
  HealthCheckResponse,
  HealthProbeResult,
  LoginRequest,
  OemPartCreateRequest,
  OemPartListResponse,
  OemPartResponse,
  OemPartUpdateRequest,
  OnboardingPhotoUploadResponse,
  ParsedBudgetDraftResponse,
  PieceCode,
  SettlementAdjustRequest,
  SettlementCalculateRequest,
  SettlementResponse,
  SettlementSignOffRequest,
  TokenResponse,
  VehicleCreateRequest,
  VehicleListResponse,
  VehicleSummaryResponse,
  VisionDamageAssessmentResponse,
  WorkshopListResponse,
} from "../types/domain";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

const DEFAULT_TIMEOUT_MS = 25000;
const HEALTH_AND_AUTH_TIMEOUT_MS = 45000;
const UPLOAD_TIMEOUT_MS = 35000;
const AUTH_STORAGE_KEY = "visio_jwt_token";

let inMemoryToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function registerUnauthorizedHandler(
  handler: (() => void) | null,
): void {
  unauthorizedHandler = handler;
}

export function getAuthToken(): string | null {
  if (inMemoryToken) {
    return inMemoryToken;
  }
  try {
    const stored = window.sessionStorage.getItem(AUTH_STORAGE_KEY);
    if (stored) {
      inMemoryToken = stored;
    }
    return stored;
  } catch {
    return null;
  }
}

export function setAuthToken(token: string): void {
  inMemoryToken = token;
  try {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, token);
  } catch {
    // Fallback solo en memoria si sessionStorage está restringido
  }
}

export function clearAuthToken(): void {
  inMemoryToken = null;
  try {
    window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
  } catch {
    // Ignorar errores de almacenamiento
  }
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly isAborted: boolean;
  readonly details: unknown;

  constructor(
    message: string,
    options: {
      status?: number;
      code?: string;
      requestId?: string | null;
      isAborted?: boolean;
      details?: unknown;
    } = {},
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = options.status ?? 0;
    this.code = options.code ?? "API_ERROR";
    this.requestId = options.requestId ?? null;
    this.isAborted = options.isAborted ?? false;
    this.details = options.details ?? null;
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, "signal"> {
  signal?: AbortSignal;
  timeoutMs?: number;
  skipAuth?: boolean;
}

export interface ApiFetchResponse<T> {
  data: T;
  status: number;
  requestId: string | null;
  latencyMs: number;
}

export interface EvidenceBlobResult {
  blob: Blob;
  sha256: string | null;
  contentType: string;
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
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

function buildAuthHeaders(
  headers: HeadersInit | undefined,
  skipAuth?: boolean,
): Record<string, string> {
  const merged: Record<string, string> = {
    Accept: "application/json",
  };
  if (headers) {
    const normalized = new Headers(headers);
    normalized.forEach((value, key) => {
      merged[key] = value;
    });
  }
  if (!skipAuth) {
    const token = getAuthToken();
    if (token && !("Authorization" in merged) && !("authorization" in merged)) {
      merged.Authorization = `Bearer ${token}`;
    }
  }
  return merged;
}

function throwFromResponseError(
  status: number,
  parsedBody: unknown,
  requestId: string | null,
): never {
  if (isApiErrorEnvelope(parsedBody)) {
    throw new ApiClientError(parsedBody.error.message, {
      status,
      code: parsedBody.error.code,
      requestId: parsedBody.error.request_id ?? requestId,
      details: parsedBody.error.details ?? null,
    });
  }

  if (
    typeof parsedBody === "object" &&
    parsedBody !== null &&
    "detail" in parsedBody
  ) {
    const detail = (parsedBody as { detail: unknown }).detail;
    const message =
      typeof detail === "string"
        ? detail
        : typeof detail === "object" &&
            detail !== null &&
            "message" in detail &&
            typeof (detail as { message: unknown }).message === "string"
          ? (detail as { message: string }).message
          : `La solicitud no pudo procesarse (HTTP ${status}).`;
    throw new ApiClientError(message, {
      status,
      code: `HTTP_${status}`,
      requestId,
      details: detail,
    });
  }

  throw new ApiClientError(
    `El servicio respondió con estado HTTP ${status}.`,
    {
      status,
      code: `HTTP_${status}`,
      requestId,
    },
  );
}

function mapNetworkOrAbortError(
  error: unknown,
  didTimeout: () => boolean,
): never {
  if (error instanceof ApiClientError) {
    throw error;
  }
  if (isAbortError(error)) {
    if (didTimeout()) {
      throw new ApiClientError(
        "El servidor excedió el tiempo de espera (en nube puede estar saliendo de reposo / cold start). Aguarde unos segundos e intente nuevamente.",
        {
          code: "REQUEST_TIMEOUT",
          isAborted: false,
        },
      );
    }
    throw new ApiClientError("Operación cancelada por el usuario.", {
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
}

export async function apiFetch<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<ApiFetchResponse<T>> {
  const {
    signal: externalSignal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers,
    skipAuth,
    ...init
  } = options;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;
  const combined = buildCombinedSignal(externalSignal, timeoutMs);
  const start = performance.now();

  try {
    const response = await fetch(url, {
      ...init,
      signal: combined.signal,
      headers: buildAuthHeaders(headers, skipAuth),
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
      if (response.status === 401 && !skipAuth && getAuthToken()) {
        clearAuthToken();
        unauthorizedHandler?.();
      }
      throwFromResponseError(response.status, parsedBody, requestId);
    }

    return {
      data: parsedBody as T,
      status: response.status,
      requestId,
      latencyMs,
    };
  } catch (error) {
    mapNetworkOrAbortError(error, combined.didTimeout);
  } finally {
    combined.cleanup();
  }
}

export async function apiFetchFormData<T>(
  path: string,
  formData: FormData,
  options: Omit<ApiRequestOptions, "body" | "method"> = {},
): Promise<ApiFetchResponse<T>> {
  const {
    signal: externalSignal,
    timeoutMs = UPLOAD_TIMEOUT_MS,
    headers,
    skipAuth,
    ...init
  } = options;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;
  const combined = buildCombinedSignal(externalSignal, timeoutMs);
  const start = performance.now();

  const resolvedHeaders = buildAuthHeaders(headers, skipAuth);
  delete resolvedHeaders["Content-Type"];
  delete resolvedHeaders["content-type"];

  try {
    const response = await fetch(url, {
      ...init,
      method: "POST",
      body: formData,
      signal: combined.signal,
      headers: resolvedHeaders,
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
      if (response.status === 401 && !skipAuth && getAuthToken()) {
        clearAuthToken();
        unauthorizedHandler?.();
      }
      throwFromResponseError(response.status, parsedBody, requestId);
    }

    return {
      data: parsedBody as T,
      status: response.status,
      requestId,
      latencyMs,
    };
  } catch (error) {
    mapNetworkOrAbortError(error, combined.didTimeout);
  } finally {
    combined.cleanup();
  }
}

export async function apiFetchBlob(
  path: string,
  options: ApiRequestOptions = {},
): Promise<EvidenceBlobResult> {
  const {
    signal: externalSignal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers,
    skipAuth,
    ...init
  } = options;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;
  const combined = buildCombinedSignal(externalSignal, timeoutMs);

  const resolvedHeaders = buildAuthHeaders(headers, skipAuth);
  resolvedHeaders.Accept = "image/webp,image/*,*/*";

  try {
    const response = await fetch(url, {
      ...init,
      signal: combined.signal,
      headers: resolvedHeaders,
    });

    const requestId = response.headers.get("X-Request-ID");
    if (!response.ok) {
      if (response.status === 401 && !skipAuth && getAuthToken()) {
        clearAuthToken();
        unauthorizedHandler?.();
      }
      let parsedBody: unknown = null;
      const contentType = response.headers.get("content-type") ?? "";
      if (contentType.includes("application/json")) {
        try {
          parsedBody = await response.json();
        } catch {
          parsedBody = null;
        }
      }
      throwFromResponseError(response.status, parsedBody, requestId);
    }

    const blob = await response.blob();
    return {
      blob,
      sha256: response.headers.get("X-Evidence-SHA256"),
      contentType: response.headers.get("content-type") ?? "image/webp",
    };
  } catch (error) {
    mapNetworkOrAbortError(error, combined.didTimeout);
  } finally {
    combined.cleanup();
  }
}

export async function checkApiHealth(
  signal?: AbortSignal,
): Promise<HealthProbeResult> {
  const combined = buildCombinedSignal(signal, HEALTH_AND_AUTH_TIMEOUT_MS);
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
        details: payload.error.details ?? null,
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
    mapNetworkOrAbortError(error, combined.didTimeout);
  } finally {
    combined.cleanup();
  }
}

export async function loginWithCredentials(
  payload: LoginRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<TokenResponse>> {
  return apiFetch<TokenResponse>("/v1/auth/login", {
    method: "POST",
    skipAuth: true,
    timeoutMs: HEALTH_AND_AUTH_TIMEOUT_MS,
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchCurrentUser(
  signal?: AbortSignal,
): Promise<ApiFetchResponse<AuthenticatedUserResponse>> {
  return apiFetch<AuthenticatedUserResponse>("/v1/auth/me", {
    method: "GET",
    signal,
  });
}

export async function listWorkshops(
  signal?: AbortSignal,
): Promise<ApiFetchResponse<WorkshopListResponse>> {
  return apiFetch<WorkshopListResponse>("/v1/claims/workshops", {
    method: "GET",
    signal,
  });
}

export async function listClaims(
  options: { estado?: string; signal?: AbortSignal } = {},
): Promise<ApiFetchResponse<ClaimListResponse>> {
  const query = options.estado
    ? `?estado=${encodeURIComponent(options.estado)}`
    : "";
  return apiFetch<ClaimListResponse>(`/v1/claims${query}`, {
    method: "GET",
    signal: options.signal,
  });
}

export async function getClaimDetail(
  claimId: string,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<ClaimDetailResponse>> {
  return apiFetch<ClaimDetailResponse>(`/v1/claims/${claimId}`, {
    method: "GET",
    signal,
  });
}

export async function createClaim(
  payload: ClaimCreateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<ClaimDetailResponse>> {
  return apiFetch<ClaimDetailResponse>("/v1/claims", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function uploadEvidencePack(
  claimId: string,
  items: Array<{ file: File; angulo: string }>,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<EvidenceUploadPackResponse>> {
  const formData = new FormData();
  for (const item of items) {
    formData.append("files", item.file, item.file.name);
    formData.append("angulos", item.angulo);
  }
  return apiFetchFormData<EvidenceUploadPackResponse>(
    `/v1/claims/${claimId}/evidence/upload-pack`,
    formData,
    { signal },
  );
}

export async function fetchEvidenceImageBlob(
  claimId: string,
  fotoId: string,
  variant: "webp" | "raw" = "webp",
  signal?: AbortSignal,
): Promise<EvidenceBlobResult> {
  return apiFetchBlob(
    `/v1/claims/${claimId}/evidence/${fotoId}/image?variant=${variant}`,
    { signal },
  );
}

export async function analyzeClaimDamage(
  claimId: string,
  payload: AnalyzeDamageRequest = {},
  signal?: AbortSignal,
): Promise<ApiFetchResponse<VisionDamageAssessmentResponse>> {
  return apiFetch<VisionDamageAssessmentResponse>(
    `/v1/claims/${claimId}/analyze-damage`,
    {
      method: "POST",
      signal,
      timeoutMs: 45000,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function calculateClaimSettlement(
  claimId: string,
  payload: SettlementCalculateRequest = {},
  signal?: AbortSignal,
): Promise<ApiFetchResponse<SettlementResponse>> {
  return apiFetch<SettlementResponse>(
    `/v1/claims/${claimId}/settlement/calculate`,
    {
      method: "POST",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function adjustClaimSettlement(
  claimId: string,
  payload: SettlementAdjustRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<SettlementResponse>> {
  return apiFetch<SettlementResponse>(
    `/v1/claims/${claimId}/settlement/adjust`,
    {
      method: "PATCH",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function signOffClaimSettlement(
  claimId: string,
  payload: SettlementSignOffRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<SettlementResponse>> {
  return apiFetch<SettlementResponse>(`/v1/claims/${claimId}/sign-off`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function clearClaimFraudBlock(
  claimId: string,
  payload: FraudClearRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<SettlementResponse>> {
  return apiFetch<SettlementResponse>(`/v1/claims/${claimId}/fraud/clear`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function rejectClaimFraud(
  claimId: string,
  payload: FraudRejectRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<SettlementResponse>> {
  return apiFetch<SettlementResponse>(`/v1/claims/${claimId}/fraud/reject`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function listClaimAuditLogs(
  claimId: string,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<ClaimAuditLogListResponse>> {
  return apiFetch<ClaimAuditLogListResponse>(
    `/v1/claims/${claimId}/audit-logs`,
    {
      method: "GET",
      signal,
    },
  );
}

export async function fetchFinOpsAnalytics(
  signal?: AbortSignal,
): Promise<ApiFetchResponse<FinOpsAnalyticsResponse>> {
  return apiFetch<FinOpsAnalyticsResponse>("/v1/analytics/finops", {
    method: "GET",
    signal,
  });
}

export async function listVehicles(
  options: { onlyVigente?: boolean; q?: string; signal?: AbortSignal } = {},
): Promise<ApiFetchResponse<VehicleListResponse>> {
  const params = new URLSearchParams();
  if (options.onlyVigente) {
    params.set("only_vigente", "true");
  }
  const trimmedQ = options.q?.trim();
  if (trimmedQ) {
    params.set("q", trimmedQ);
  }
  const query = params.toString();
  return apiFetch<VehicleListResponse>(
    `/v1/vehicles${query ? `?${query}` : ""}`,
    {
      method: "GET",
      signal: options.signal,
    },
  );
}

export async function createVehicle(
  payload: VehicleCreateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<VehicleSummaryResponse>> {
  return apiFetch<VehicleSummaryResponse>("/v1/vehicles", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function uploadVehicleOnboardingPhotos(
  vehicleId: string,
  items: Array<{ file: File; angulo: AnguloFoto }>,
  options: {
    observacionesAlta?: string;
    danosPreexistentesPiezas?: PieceCode[];
  } = {},
  signal?: AbortSignal,
): Promise<ApiFetchResponse<OnboardingPhotoUploadResponse>> {
  const formData = new FormData();
  for (const item of items) {
    formData.append("files", item.file, item.file.name);
    formData.append("angulos", item.angulo);
  }
  const obs = options.observacionesAlta?.trim();
  if (obs) {
    formData.append("observaciones_alta", obs);
  }
  if (
    options.danosPreexistentesPiezas &&
    options.danosPreexistentesPiezas.length > 0
  ) {
    formData.append(
      "danos_preexistentes_piezas",
      JSON.stringify(options.danosPreexistentesPiezas),
    );
  }
  return apiFetchFormData<OnboardingPhotoUploadResponse>(
    `/v1/vehicles/${vehicleId}/onboarding-photos`,
    formData,
    { signal },
  );
}

export async function fetchOnboardingPhotoBlob(
  vehicleId: string,
  photoId: string,
  signal?: AbortSignal,
): Promise<EvidenceBlobResult> {
  return apiFetchBlob(
    `/v1/vehicles/${vehicleId}/onboarding-photos/${photoId}/image`,
    { signal },
  );
}

export async function listBaremoRules(
  options: {
    versionBaremo?: string;
    onlyVigente?: boolean;
    codigoPieza?: PieceCode;
    signal?: AbortSignal;
  } = {},
): Promise<ApiFetchResponse<BaremoRuleListResponse>> {
  const params = new URLSearchParams();
  if (options.versionBaremo) {
    params.set("version_baremo", options.versionBaremo);
  }
  if (options.onlyVigente !== undefined) {
    params.set("only_vigente", String(options.onlyVigente));
  }
  if (options.codigoPieza) {
    params.set("codigo_pieza", options.codigoPieza);
  }
  const query = params.toString();
  return apiFetch<BaremoRuleListResponse>(
    `/v1/admin/baremo${query ? `?${query}` : ""}`,
    {
      method: "GET",
      signal: options.signal,
    },
  );
}

export async function createBaremoRule(
  payload: BaremoRuleCreateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<BaremoRuleResponse>> {
  return apiFetch<BaremoRuleResponse>("/v1/admin/baremo", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function updateBaremoRule(
  ruleId: string,
  payload: BaremoRuleUpdateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<BaremoRuleResponse>> {
  return apiFetch<BaremoRuleResponse>(`/v1/admin/baremo/${ruleId}`, {
    method: "PATCH",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function bulkUpdateBaremoTariffs(
  payload: BaremoBulkTariffUpdateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<BaremoBulkTariffUpdateResponse>> {
  return apiFetch<BaremoBulkTariffUpdateResponse>(
    "/v1/admin/baremo/bulk-tariffs",
    {
      method: "POST",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function downloadBaremoTemplateXlsx(
  signal?: AbortSignal,
): Promise<Blob> {
  const result = await apiFetchBlob("/v1/admin/baremo/template-xlsx", {
    signal,
    headers: {
      Accept:
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
    },
  });
  return result.blob;
}

export async function importBaremoExcel(
  file: File,
  options: {
    versionBaremo?: string;
    replaceActiveVersion?: boolean;
    signal?: AbortSignal;
  } = {},
): Promise<ApiFetchResponse<BaremoExcelImportResponse>> {
  const formData = new FormData();
  formData.append("file", file, file.name);
  if (options.versionBaremo?.trim()) {
    formData.append("version_baremo", options.versionBaremo.trim());
  }
  formData.append(
    "replace_active_version",
    String(options.replaceActiveVersion ?? true),
  );
  return apiFetchFormData<BaremoExcelImportResponse>(
    "/v1/admin/baremo/import-excel",
    formData,
    { signal: options.signal },
  );
}

export async function listOemParts(
  options: {
    q?: string;
    vinPrefijo?: string;
    codigoPieza?: PieceCode;
    signal?: AbortSignal;
  } = {},
): Promise<ApiFetchResponse<OemPartListResponse>> {
  const params = new URLSearchParams();
  if (options.q?.trim()) {
    params.set("q", options.q.trim());
  }
  if (options.vinPrefijo?.trim()) {
    params.set("vin_prefijo", options.vinPrefijo.trim().toUpperCase());
  }
  if (options.codigoPieza) {
    params.set("codigo_pieza", options.codigoPieza);
  }
  const query = params.toString();
  return apiFetch<OemPartListResponse>(
    `/v1/admin/oem-parts${query ? `?${query}` : ""}`,
    {
      method: "GET",
      signal: options.signal,
    },
  );
}

export async function createOemPart(
  payload: OemPartCreateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<OemPartResponse>> {
  return apiFetch<OemPartResponse>("/v1/admin/oem-parts", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function updateOemPart(
  partId: string,
  payload: OemPartUpdateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<OemPartResponse>> {
  return apiFetch<OemPartResponse>(`/v1/admin/oem-parts/${partId}`, {
    method: "PATCH",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function listAdminUsers(
  signal?: AbortSignal,
): Promise<ApiFetchResponse<AdminUserListResponse>> {
  return apiFetch<AdminUserListResponse>("/v1/admin/users", {
    method: "GET",
    signal,
  });
}

export async function createAdminUser(
  payload: AdminUserCreateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<AdminUserResponse>> {
  return apiFetch<AdminUserResponse>("/v1/admin/users", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function updateAdminUser(
  userId: string,
  payload: AdminUserUpdateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<AdminUserResponse>> {
  return apiFetch<AdminUserResponse>(`/v1/admin/users/${userId}`, {
    method: "PATCH",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function parseBudgetDocument(
  file: File,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<ParsedBudgetDraftResponse>> {
  const formData = new FormData();
  formData.append("file", file, file.name);
  return apiFetchFormData<ParsedBudgetDraftResponse>(
    "/v1/claims/budgets/parse-document",
    formData,
    { signal, timeoutMs: 45000 },
  );
}

export async function createClaimBudgetSupplement(
  claimId: string,
  payload: ClaimBudgetCreateRequest,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<ClaimBudgetResponse>> {
  return apiFetch<ClaimBudgetResponse>(`/v1/claims/${claimId}/budgets`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function downloadSettlementPdf(
  claimId: string,
  fallbackFilename: string,
  signal?: AbortSignal,
): Promise<{ blob: Blob; filename: string; sha256: string | null }> {
  const url = `${API_BASE_URL}/v1/claims/${claimId}/settlement/export-pdf`;
  const combined = buildCombinedSignal(signal, DEFAULT_TIMEOUT_MS);
  const resolvedHeaders = buildAuthHeaders({ Accept: "application/pdf,*/*" });

  try {
    const response = await fetch(url, {
      method: "GET",
      signal: combined.signal,
      headers: resolvedHeaders,
    });

    const requestId = response.headers.get("X-Request-ID");
    if (!response.ok) {
      let parsedBody: unknown = null;
      const contentType = response.headers.get("content-type") ?? "";
      if (contentType.includes("application/json")) {
        try {
          parsedBody = await response.json();
        } catch {
          parsedBody = null;
        }
      }
      throwFromResponseError(response.status, parsedBody, requestId);
    }

    const blob = await response.blob();
    const disposition = response.headers.get("content-disposition") ?? "";
    const match = /filename="?([^";]+)"?/i.exec(disposition);
    const filename = match?.[1]?.trim() || fallbackFilename;
    return {
      blob,
      filename,
      sha256: response.headers.get("X-Document-SHA256"),
    };
  } catch (error) {
    mapNetworkOrAbortError(error, combined.didTimeout);
  } finally {
    combined.cleanup();
  }
}

export async function fetchDlqIncidents(
  signal?: AbortSignal,
): Promise<ApiFetchResponse<DlqListResponse>> {
  return apiFetch<DlqListResponse>("/v1/analytics/dlq", {
    method: "GET",
    signal,
  });
}

export async function retryDlqClaim(
  claimId: string,
  signal?: AbortSignal,
): Promise<ApiFetchResponse<DlqRetryResponse>> {
  return apiFetch<DlqRetryResponse>(`/v1/analytics/dlq/${claimId}/retry`, {
    method: "POST",
    signal,
  });
}
