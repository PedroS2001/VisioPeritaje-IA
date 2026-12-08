import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Cpu,
  Database,
  ExternalLink,
  Layers,
  Lock,
  Server,
  ShieldAlert,
} from "lucide-react";

import { API_BASE_URL, ApiClientError, checkApiHealth } from "./api/client";
import { AppShell, type ApiConnectionPhase } from "./components/AppShell";
import type { HealthProbeResult } from "./types/domain";

function formatTimestamp(isoUtc: string): string {
  const parsed = new Date(isoUtc);
  if (Number.isNaN(parsed.getTime())) {
    return isoUtc;
  }
  return new Intl.DateTimeFormat("es-AR", {
    dateStyle: "short",
    timeStyle: "medium",
  }).format(parsed);
}

export function App() {
  const [probe, setProbe] = useState<HealthProbeResult | null>(null);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const activeControllerRef = useRef<AbortController | null>(null);

  const runHealthProbe = useCallback(async () => {
    activeControllerRef.current?.abort();
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const result = await checkApiHealth(controller.signal);
      if (activeControllerRef.current === controller) {
        setProbe(result);
        setError(null);
      }
    } catch (err) {
      if (activeControllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "Error inesperado al verificar la disponibilidad del servidor.",
              { code: "UNKNOWN_ERROR" },
            ),
          );
        }
      }
    } finally {
      if (activeControllerRef.current === controller) {
        setIsLoading(false);
        activeControllerRef.current = null;
      }
    }
  }, []);

  const handleCancelProbe = useCallback(() => {
    activeControllerRef.current?.abort();
  }, []);

  useEffect(() => {
    void runHealthProbe();
    return () => {
      activeControllerRef.current?.abort();
    };
  }, [runHealthProbe]);

  const health = probe?.data ?? null;

  let connectionPhase: ApiConnectionPhase = "checking";
  if (isLoading && !health && !error) {
    connectionPhase = "checking";
  } else if (error) {
    connectionPhase = "disconnected";
  } else if (health) {
    connectionPhase =
      health.status === "ok" && health.postgres_pgvector && health.redis
        ? "connected"
        : "degraded";
  }

  return (
    <AppShell
      connectionPhase={connectionPhase}
      httpStatus={probe?.httpStatus ?? (error?.status || null)}
      latencyMs={probe?.latencyMs ?? null}
      llmBackend={health?.llm_backend ?? null}
      isLoading={isLoading}
      onRefresh={() => void runHealthProbe()}
      onCancel={handleCancelProbe}
    >
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-slate-800 bg-[#111827] p-5 sm:flex-row sm:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 text-xs font-semibold text-sky-300">
              Infraestructura Base
            </span>
            <span className="text-xs text-slate-400">
              Endpoint en vivo:{" "}
              <code className="rounded bg-slate-900 px-1.5 py-0.5 text-slate-200">
                {API_BASE_URL}/v1/health
              </code>
            </span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-50 sm:text-2xl">
            Estado Operativo de Plataforma
          </h1>
          <p className="text-sm text-slate-300">
            Monitoreo en tiempo real del backend FastAPI, base híbrida PostgreSQL 16 + pgvector y
            caché Redis 7 antes de habilitar captura de siniestros y liquidación CESVI.
          </p>
        </div>

        <a
          href={`${API_BASE_URL}/docs`}
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-h-10 shrink-0 items-center justify-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/15 px-4 py-2 text-sm font-medium text-sky-200 transition-colors hover:bg-sky-500/25"
        >
          <span>Abrir Swagger /docs</span>
          <ExternalLink className="h-4 w-4" aria-hidden="true" />
        </a>
      </section>

      {error ? (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/40 p-4 text-sm text-rose-100"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" aria-hidden="true" />
            <div className="min-w-0 flex-1 space-y-1">
              <p className="font-semibold text-rose-200">
                {error.isAborted
                  ? "Verificación de conectividad cancelada"
                  : "No se pudo validar el estado del backend"}
              </p>
              <p className="text-rose-200/90">{error.message}</p>
              <p className="text-xs text-rose-300/80">
                Código: <code>{error.code}</code>
                {error.requestId ? (
                  <>
                    {" "}
                    · Request ID: <code>{error.requestId}</code>
                  </>
                ) : null}
              </p>
            </div>
          </div>
        </div>
      ) : null}

      {!error && health && connectionPhase === "degraded" ? (
        <div
          role="alert"
          className="rounded-xl border border-amber-500/40 bg-amber-950/35 p-4 text-sm text-amber-100"
        >
          <div className="flex items-start gap-3">
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" aria-hidden="true" />
            <div className="space-y-1">
              <p className="font-semibold text-amber-200">
                Dependencia crítica degradada (HTTP {probe?.httpStatus ?? 503})
              </p>
              <p className="text-amber-200/90">
                El servidor FastAPI respondió, pero PostgreSQL/pgvector o Redis no superaron el
                chequeo de salud. Verifique los contenedores de infraestructura y vuelva a intentar.
              </p>
            </div>
          </div>
        </div>
      ) : null}

      <section aria-labelledby="services-heading" className="space-y-3">
        <h2 id="services-heading" className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          Servicios Críticos Conectados
        </h2>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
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
            <dl className="mt-4 space-y-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Servicio</dt>
                <dd className="font-medium text-slate-200">{health?.service ?? "—"}</dd>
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
                <dd className="max-w-[140px] truncate font-mono text-[11px] text-slate-300">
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
                {health ? (health.postgres_pgvector ? "Operativo" : "Falla") : "Pendiente"}
              </span>
            </div>
            <dl className="mt-4 space-y-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Conexión SQL</dt>
                <dd className="font-medium text-slate-200">
                  {health ? (health.postgres ? "Conectado" : "Sin conexión") : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Extensión disponible</dt>
                <dd className="font-medium text-slate-200">
                  {health ? (health.pgvector_extension_available ? "Sí" : "No") : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Extensión instalada</dt>
                <dd className="font-medium text-slate-200">
                  {health
                    ? health.pgvector_extension_installed
                      ? "Activa"
                      : "Pendiente migración 1.1"
                    : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Índice antifraude</dt>
                <dd className="font-medium text-slate-200">HNSW 768d (Cos ≥ 0.88)</dd>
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
            <dl className="mt-4 space-y-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Rate Limit (API4)</dt>
                <dd className="font-medium text-slate-200">20 siniestros/h · 10/min IA</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Circuit Breaker</dt>
                <dd className="font-medium text-slate-200">5 fallos → DLQ manual</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Cola DLQ</dt>
                <dd className="font-mono text-[11px] text-slate-300">dlq:vlm_failed</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Último chequeo</dt>
                <dd className="tabular-nums text-slate-300">
                  {health ? formatTimestamp(health.timestamp_utc) : "—"}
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
            <dl className="mt-4 space-y-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Patrón</dt>
                <dd className="font-medium text-slate-200">Strategy (Hot-Swap)</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Proveedores</dt>
                <dd className="font-medium text-slate-200">Gemini / Ollama / Mock</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Tope FinOps</dt>
                <dd className="font-medium tabular-nums text-slate-200">USD 0.025 / siniestro</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-400">Campos monetarios VLM</dt>
                <dd className="font-semibold text-emerald-300">0 (Prohibido)</dd>
              </div>
            </dl>
          </article>
        </div>
      </section>

      <section
        aria-labelledby="invariants-heading"
        className="rounded-xl border border-slate-800 bg-[#111827] p-5"
      >
        <div className="flex items-center gap-2">
          <Lock className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <h2 id="invariants-heading" className="text-sm font-semibold text-slate-100">
            Invariantes Arquitectónicos Activos
          </h2>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
            <p className="text-xs font-semibold text-sky-300">1. Barrera Forense a Costo USD 0</p>
            <p className="mt-1 text-xs text-slate-300">
              Pre-escalado WebP 1024×1024 en navegador y validación OpenCV (Laplaciano &gt; 100,
              EXIF, ELA, SHA-256) antes de consumir tokens de visión.
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
            <p className="text-xs font-semibold text-emerald-300">
              2. Frontera IA vs. Determinismo CESVI
            </p>
            <p className="mt-1 text-xs text-slate-300">
              El VLM describe daños físicos sin precios. Baremo CESVI, repuestos VIN, franquicia y
              Destrucción Total ≥ 80% operan con <code>Decimal</code> ACID.
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
            <p className="text-xs font-semibold text-amber-300">3. Blindaje OWASP y Ley 25.326</p>
            <p className="mt-1 text-xs text-slate-300">
              Cabeceras HTTP seguras, RLS multi-tenant, sanitizador LLM01, rate limit Redis y
              enmascaramiento de PII en logs y evidencia visual.
            </p>
          </div>
        </div>
      </section>
    </AppShell>
  );
}

export default App;
