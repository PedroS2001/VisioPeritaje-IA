import {
  Cpu,
  Database,
  ExternalLink,
  Layers,
  Lock,
  RefreshCw,
  Server,
  ShieldAlert,
} from "lucide-react";

import { API_BASE_URL, ApiClientError } from "../api/client";
import type { ApiConnectionPhase } from "../components/AppShell";
import { ErrorAlert } from "../components/ErrorAlert";
import { formatDateTimeAr, type HealthProbeResult } from "../types/domain";

interface SystemHealthPageProps {
  probe: HealthProbeResult | null;
  error: ApiClientError | null;
  connectionPhase: ApiConnectionPhase;
  isLoading?: boolean;
  onRetry: () => void;
}

export function SystemHealthPage({
  probe,
  error,
  connectionPhase,
  isLoading = false,
  onRetry,
}: SystemHealthPageProps) {
  const health = probe?.data ?? null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-xl font-semibold tracking-tight text-white">
            Estado del Sistema
          </h1>
          <span
            data-testid="active-vlm-badge"
            className="rounded-md border border-sky-500/35 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-200"
          >
            VLM: <strong>{health?.llm_backend ?? "mock"}</strong>
          </span>
          <span className="hidden text-xs text-slate-400 md:inline">
            <code>{API_BASE_URL}/v1/health</code>
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isLoading}
            onClick={onRetry}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Reverificar</span>
          </button>

          <a
            href={`${API_BASE_URL}/docs`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25"
          >
            <span>Swagger /docs</span>
            <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        </div>
      </div>

      {error ? (
        <ErrorAlert
          error={error}
          title="No se pudo validar el estado del backend"
          onRetry={onRetry}
        />
      ) : null}

      {!error && health && connectionPhase === "degraded" ? (
        <div
          role="alert"
          className="rounded-xl border border-amber-500/40 bg-amber-950/35 p-4 text-sm text-amber-100"
        >
          <div className="flex items-start gap-3">
            <ShieldAlert
              className="mt-0.5 h-5 w-5 shrink-0 text-amber-400"
              aria-hidden="true"
            />
            <div className="space-y-1">
              <p className="font-semibold text-amber-200">
                Dependencia crítica degradada (HTTP {probe?.httpStatus ?? 503})
              </p>
              <p className="text-xs text-amber-200/90">
                El servidor FastAPI respondió, pero PostgreSQL/pgvector o Redis
                no superaron el chequeo de salud.
              </p>
            </div>
          </div>
        </div>
      ) : null}

      <section aria-labelledby="services-heading">
        <h2 id="services-heading" className="visually-hidden">
          Servicios Críticos Conectados
        </h2>

        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
          <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Server className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <span>API FastAPI</span>
              </div>
              <span
                className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                  health && !error
                    ? "bg-emerald-500/15 text-emerald-300"
                    : error
                      ? "bg-rose-500/15 text-rose-300"
                      : "bg-slate-800 text-slate-300"
                }`}
              >
                {health && !error
                  ? `HTTP ${probe?.httpStatus ?? 200}`
                  : error
                    ? "Sin respuesta"
                    : "Consultando"}
              </span>
            </div>
            <dl className="mt-3.5 space-y-1.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Servicio</dt>
                <dd className="font-medium text-slate-200">
                  {health?.service ?? "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Versión / Entorno</dt>
                <dd className="font-medium text-slate-200">
                  {health ? `${health.version} (${health.environment})` : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Latencia</dt>
                <dd className="font-medium tabular-nums text-slate-200">
                  {probe ? `${probe.latencyMs} ms` : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">X-Request-ID</dt>
                <dd className="max-w-[130px] truncate font-mono text-[11px] text-slate-300">
                  {probe?.requestId ?? error?.requestId ?? "—"}
                </dd>
              </div>
            </dl>
          </article>

          <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Database className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <span>PostgreSQL + pgvector</span>
              </div>
              <span
                className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                  health?.postgres_pgvector
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-rose-500/15 text-rose-300"
                }`}
              >
                {health
                  ? health.postgres_pgvector
                    ? "Operativo"
                    : "Falla"
                  : "Pendiente"}
              </span>
            </div>
            <dl className="mt-3.5 space-y-1.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Conexión SQL</dt>
                <dd className="font-medium text-slate-200">
                  {health ? (health.postgres ? "Conectado" : "Sin conexión") : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Extensión disponible</dt>
                <dd className="font-medium text-slate-200">
                  {health
                    ? health.pgvector_extension_available
                      ? "Sí"
                      : "No"
                    : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Extensión instalada</dt>
                <dd className="font-medium text-slate-200">
                  {health
                    ? health.pgvector_extension_installed
                      ? "Activa"
                      : "Pendiente"
                    : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Índice antifraude</dt>
                <dd className="font-medium text-slate-200">
                  HNSW 768d (Cos ≥ 0.88)
                </dd>
              </div>
            </dl>
          </article>

          <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Layers className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <span>Redis 7</span>
              </div>
              <span
                className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                  health?.redis
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-rose-500/15 text-rose-300"
                }`}
              >
                {health ? (health.redis ? "PONG OK" : "Caído") : "Pendiente"}
              </span>
            </div>
            <dl className="mt-3.5 space-y-1.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Rate Limit (API4)</dt>
                <dd className="font-medium text-slate-200">
                  20 siniestros/h · 10/min IA
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Circuit Breaker</dt>
                <dd className="font-medium text-slate-200">
                  5 fallos → DLQ manual
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Cola DLQ</dt>
                <dd className="font-mono text-[11px] text-slate-300">
                  dlq:vlm_failed
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Último chequeo</dt>
                <dd className="tabular-nums text-slate-300">
                  {health ? formatDateTimeAr(health.timestamp_utc) : "—"}
                </dd>
              </div>
            </dl>
          </article>

          <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Cpu className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <span>Motor VLM Local-Ready</span>
              </div>
              <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-xs font-medium text-sky-300">
                {health?.llm_backend ?? "mock"}
              </span>
            </div>
            <dl className="mt-3.5 space-y-1.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Patrón</dt>
                <dd className="font-medium text-slate-200">Strategy (Hot-Swap)</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Proveedores</dt>
                <dd className="font-medium text-slate-200">
                  Gemini / Ollama / Mock
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Tope FinOps</dt>
                <dd className="font-medium tabular-nums text-slate-200">
                  USD 0.025 / siniestro
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Campos monetarios VLM</dt>
                <dd className="font-semibold text-emerald-300">0 (Prohibido)</dd>
              </div>
            </dl>
          </article>
        </div>
      </section>

      <details className="ui-details rounded-xl border border-slate-800 bg-[#111827] p-4">
        <summary className="text-sm font-semibold text-slate-200">
          <Lock className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <span>Invariantes arquitectónicos activos (3)</span>
        </summary>
        <div className="mt-3.5 grid grid-cols-1 gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
            <p className="text-xs font-semibold text-sky-300">
              1. Barrera Forense a Costo USD 0
            </p>
            <p className="mt-1 text-xs text-slate-300">
              Pre-escalado WebP 1024×1024 en navegador y validación OpenCV
              (Laplaciano &gt; 100, EXIF, ELA, SHA-256) antes de consumir tokens
              de visión.
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
            <p className="text-xs font-semibold text-emerald-300">
              2. Frontera IA vs. Determinismo CESVI
            </p>
            <p className="mt-1 text-xs text-slate-300">
              El VLM describe daños físicos sin precios. Baremo CESVI, repuestos
              VIN, franquicia y Destrucción Total ≥ 80% operan con{" "}
              <code>Decimal</code> ACID.
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
            <p className="text-xs font-semibold text-amber-300">
              3. Blindaje OWASP y Ley 25.326
            </p>
            <p className="mt-1 text-xs text-slate-300">
              Cabeceras HTTP seguras, RLS multi-tenant, sanitizador LLM01, rate
              limit Redis y enmascaramiento de PII en logs y evidencia visual.
            </p>
          </div>
        </div>
      </details>
    </div>
  );
}
