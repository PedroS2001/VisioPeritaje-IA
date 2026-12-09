import {
  AlertTriangle,
  Ban,
  CameraOff,
  ClockAlert,
  Info,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";

import { ApiClientError } from "../api/client";

interface ErrorAlertProps {
  error: ApiClientError | string | null;
  title?: string;
  onRetry?: () => void;
  onDismiss?: () => void;
  className?: string;
}

interface TranslatedErrorCopy {
  heading: string;
  guidance: string;
  actionHint?: string;
  variant: "danger" | "warning" | "info";
}

function extractForensicDetailText(details: unknown): string | null {
  if (!details || typeof details !== "object") {
    return null;
  }
  const d = details as Record<string, unknown>;
  const parts: string[] = [];
  if (typeof d.filename === "string" && d.filename) {
    parts.push(`Archivo: ${d.filename}`);
  }
  if (typeof d.laplacian_variance === "number" || typeof d.laplacian_variance === "string") {
    parts.push(`Nitidez Laplaciana medida: ${d.laplacian_variance} (mínimo requerido > 100)`);
  }
  if (typeof d.mean_brightness === "number" || typeof d.mean_brightness === "string") {
    parts.push(`Brillo medio: ${d.mean_brightness} (mínimo requerido > 30)`);
  }
  return parts.length > 0 ? parts.join(" · ") : null;
}

function translateApiError(
  error: ApiClientError | string,
  customTitle?: string,
): TranslatedErrorCopy {
  if (typeof error === "string") {
    return {
      heading: customTitle ?? "No se pudo completar la operación",
      guidance: error,
      variant: "danger",
    };
  }

  if (error.isAborted || error.code === "REQUEST_ABORTED") {
    return {
      heading: customTitle ?? "Operación cancelada por el usuario",
      guidance:
        "La solicitud fue detenida antes de completarse. Puede reintentarla o modificar los datos sin perder su trabajo.",
      variant: "info",
    };
  }

  if (error.status === 422 || error.code.startsWith("FORENSICS_")) {
    const forensicExtra = extractForensicDetailText(error.details);
    return {
      heading: customTitle ?? "Validación técnica o forense rechazada (Costo IA: USD 0)",
      guidance: error.message,
      actionHint:
        forensicExtra ??
        "Verifique iluminación, enfoque firme del vehículo y datos obligatorios antes de volver a enviar.",
      variant: "warning",
    };
  }

  if (error.status === 429) {
    return {
      heading: customTitle ?? "Límite de frecuencia alcanzado (Protección API4)",
      guidance: error.message || "Se superó temporalmente la cuota de consultas permitida.",
      actionHint: "Aguarde unos segundos antes de reintentar la operación.",
      variant: "warning",
    };
  }

  if (error.status === 503 || error.status === 502) {
    return {
      heading: customTitle ?? "Servicio de visión temporalmente no disponible",
      guidance:
        error.message ||
        "El proveedor VLM no pudo responder en este momento. El expediente se resguarda sin afectar el plazo legal Art. 56.",
      actionHint:
        "Puede reintentar el análisis o derivar el siniestro a auditoría humana manual.",
      variant: "warning",
    };
  }

  if (error.status === 409) {
    return {
      heading: customTitle ?? "Acción bloqueada por regla de negocio",
      guidance: error.message,
      actionHint:
        "Revise si el expediente ya posee una liquidación oficial firmada o si requiere intervención de Gerencia Antifraude (EXC-03).",
      variant: "warning",
    };
  }

  if (error.status === 401) {
    return {
      heading: customTitle ?? "Autenticación requerida o credenciales inválidas",
      guidance:
        error.message || "Su sesión expiró o las credenciales ingresadas no son válidas.",
      actionHint: "Verifique su correo y contraseña o seleccione un perfil demo.",
      variant: "danger",
    };
  }

  if (error.status === 403) {
    return {
      heading: customTitle ?? "Permiso insuficiente para su rol RBAC",
      guidance:
        error.message ||
        "Su perfil actual no está autorizado para ejecutar esta acción.",
      actionHint:
        "Ingrese con el rol correspondiente (Perito Auditor o Gerencia Antifraude).",
      variant: "warning",
    };
  }

  return {
    heading: customTitle ?? "Error al comunicarse con la plataforma",
    guidance: error.message,
    actionHint:
      error.code === "NETWORK_ERROR" || error.code === "REQUEST_TIMEOUT"
        ? "Compruebe que el backend FastAPI esté operativo e intente nuevamente."
        : undefined,
    variant: "danger",
  };
}

export function ErrorAlert({
  error,
  title,
  onRetry,
  onDismiss,
  className = "",
}: ErrorAlertProps) {
  if (!error) {
    return null;
  }

  const translated = translateApiError(error, title);
  const apiError = error instanceof ApiClientError ? error : null;

  const palette =
    translated.variant === "info"
      ? {
          box: "border-sky-500/40 bg-sky-950/40 text-sky-100",
          title: "text-sky-200",
          sub: "text-sky-200/85",
          meta: "text-sky-300/80",
          btn: "border-sky-500/40 bg-sky-500/15 text-sky-100 hover:bg-sky-500/25",
          Icon: Info,
          iconColor: "text-sky-400",
        }
      : translated.variant === "warning"
        ? {
            box: "border-amber-500/45 bg-amber-950/35 text-amber-100",
            title: "text-amber-200",
            sub: "text-amber-100/90",
            meta: "text-amber-300/80",
            btn: "border-amber-500/40 bg-amber-500/15 text-amber-100 hover:bg-amber-500/25",
            Icon:
              apiError?.status === 422
                ? CameraOff
                : apiError?.status === 429
                  ? ClockAlert
                  : ShieldAlert,
            iconColor: "text-amber-400",
          }
        : {
            box: "border-rose-500/45 bg-rose-950/40 text-rose-100",
            title: "text-rose-200",
            sub: "text-rose-100/90",
            meta: "text-rose-300/80",
            btn: "border-rose-500/40 bg-rose-500/15 text-rose-100 hover:bg-rose-500/25",
            Icon: apiError?.status === 403 ? Ban : AlertTriangle,
            iconColor: "text-rose-400",
          };

  const Icon = palette.Icon;

  return (
    <div
      role="alert"
      className={`rounded-xl border p-4 text-sm ${palette.box} ${className}`.trim()}
    >
      <div className="flex items-start gap-3">
        <Icon
          className={`mt-0.5 h-5 w-5 shrink-0 ${palette.iconColor}`}
          aria-hidden="true"
        />
        <div className="min-w-0 flex-1 space-y-1.5">
          <p className={`font-semibold ${palette.title}`}>{translated.heading}</p>
          <p className={palette.sub}>{translated.guidance}</p>
          {translated.actionHint ? (
            <p className={`text-xs ${palette.meta}`}>{translated.actionHint}</p>
          ) : null}
          {apiError && (apiError.status > 0 || apiError.requestId) ? (
            <p className={`text-[11px] ${palette.meta}`}>
              {apiError.status > 0 ? `HTTP ${apiError.status}` : apiError.code}
              {apiError.requestId ? ` · Referencia soporte: ${apiError.requestId}` : ""}
            </p>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className={`inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${palette.btn}`}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Reintentar</span>
            </button>
          ) : null}
          {onDismiss ? (
            <button
              type="button"
              onClick={onDismiss}
              aria-label="Cerrar alerta"
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/60 text-slate-300 transition-colors hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
