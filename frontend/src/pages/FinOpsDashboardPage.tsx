import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Clock,
  DollarSign,
  FileSearch,
  Lock,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  X,
} from "lucide-react";

import {
  ApiClientError,
  fetchDlqIncidents,
  fetchFinOpsAnalytics,
  retryDlqClaim,
} from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import {
  CLAIM_STATUS_LABELS,
  formatArs,
  formatDateAr,
  formatDateTimeAr,
  formatUsd,
  parseDecimalDisplay,
  SLA_SEMAPHORE_LABELS,
  VLM_BACKEND_LABELS,
  VLM_TIER_LABELS,
  type DlqListResponse,
  type FinOpsAnalyticsResponse,
  type SiniestroEstado,
  type SlaSemaphoreStatus,
  type UserRole,
} from "../types/domain";

interface FinOpsDashboardPageProps {
  userRole: UserRole;
  onOpenConsole: (claimId: string) => void;
}

type FinOpsTab = "costs" | "antifraud" | "sla" | "dlq";

const SLA_ORDER: SlaSemaphoreStatus[] = ["VERDE", "AMARILLO", "ROJO", "VENCIDO"];

function getSlaCardPalette(status: SlaSemaphoreStatus): string {
  switch (status) {
    case "VERDE":
      return "border-emerald-500/40 bg-emerald-950/25 text-emerald-300";
    case "AMARILLO":
      return "border-amber-500/40 bg-amber-950/25 text-amber-300";
    case "ROJO":
      return "border-rose-500/45 bg-rose-950/30 text-rose-300";
    case "VENCIDO":
      return "border-rose-600/60 bg-rose-950/50 text-rose-200";
  }
}

export function FinOpsDashboardPage({
  userRole,
  onOpenConsole,
}: FinOpsDashboardPageProps) {
  const [data, setData] = useState<FinOpsAnalyticsResponse | null>(null);
  const [dlqData, setDlqData] = useState<DlqListResponse | null>(null);
  const [activeTab, setActiveTab] = useState<FinOpsTab>("costs");
  const [isLoading, setIsLoading] = useState<boolean>(userRole !== "TALLER");
  const [retryingClaimId, setRetryingClaimId] = useState<string | null>(null);
  const [dlqFeedback, setDlqFeedback] = useState<string | null>(null);
  const [error, setError] = useState<ApiClientError | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const loadAnalytics = useCallback(async () => {
    if (userRole === "TALLER") {
      setIsLoading(false);
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const [res, dlqRes] = await Promise.all([
        fetchFinOpsAnalytics(controller.signal),
        fetchDlqIncidents(controller.signal),
      ]);
      if (controllerRef.current === controller) {
        setData(res.data);
        setDlqData(dlqRes.data);
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError("No se pudieron cargar las métricas FinOps."),
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsLoading(false);
        controllerRef.current = null;
      }
    }
  }, [userRole]);

  const handleRetryDlqClaim = async (claimId: string) => {
    if (retryingClaimId) {
      return;
    }
    setRetryingClaimId(claimId);
    setError(null);
    setDlqFeedback(null);

    try {
      const res = await retryDlqClaim(claimId);
      const out = res.data;
      setDlqFeedback(
        out.fallback_triggered
          ? `Expediente ${out.numero_siniestro} reintentado, pero continuó en fallback (${out.degraded_reason ?? "sin detalle"}). AuditLog ${out.audit_log_id.slice(0, 8)}.`
          : `Expediente ${out.numero_siniestro} reprocesado correctamente vía ${out.vlm_backend} (${out.removed_dlq_entries} incidente/s limpiado/s). AuditLog ${out.audit_log_id.slice(0, 8)}.`,
      );
      await loadAnalytics();
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err
          : new ApiClientError("No se pudo reprocesar el incidente de la cola DLQ."),
      );
    } finally {
      setRetryingClaimId(null);
    }
  };

  useEffect(() => {
    void loadAnalytics();
    return () => {
      controllerRef.current?.abort();
    };
  }, [loadAnalytics]);

  if (userRole === "TALLER") {
    return (
      <section className="rounded-xl border border-amber-500/40 bg-amber-950/25 p-6 text-sm text-amber-100 space-y-2">
        <div className="flex items-center gap-2 font-semibold text-amber-200">
          <Lock className="h-5 w-5" aria-hidden="true" />
          <h1>Tablero FinOps y Antifraude restringido</h1>
        </div>
        <p className="text-xs text-amber-100/90">
          Las métricas de costos IA, ahorros CESVI y alertas antifraude están
          reservadas para <strong>PERITO_AUDITOR</strong> y{" "}
          <strong>GERENTE_ANTIFRAUDE</strong>.
        </p>
      </section>
    );
  }

  const dailyCost = parseDecimalDisplay(data?.daily_ai_cost_usd, 0);
  const dailyBudget = Math.max(
    0.000001,
    parseDecimalDisplay(data?.daily_budget_usd, 1),
  );
  const dailyBudgetPct = Math.min(
    100,
    Math.max(0, Math.round((dailyCost / dailyBudget) * 100)),
  );

  const maxCosine = parseDecimalDisplay(data?.max_cosine_similarity_observed, 0);
  const providerDisplay = data
    ? VLM_BACKEND_LABELS[data.active_llm_backend] ?? data.active_llm_backend
    : "—";

  return (
    <div className="space-y-4">
      {/* Cabecera en 1 línea */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-xl font-semibold tracking-tight text-white">
            FinOps y Antifraude
          </h1>
          {data ? (
            <span
              data-testid="active-vlm-badge"
              className="rounded-md border border-sky-500/35 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-200"
            >
              VLM: <strong>{providerDisplay}</strong>
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={isLoading}
            onClick={() => void loadAnalytics()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Actualizar</span>
          </button>

          {isLoading ? (
            <button
              type="button"
              onClick={() => controllerRef.current?.abort()}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 text-xs font-medium text-rose-200"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cancelar</span>
            </button>
          ) : null}
        </div>
      </div>

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadAnalytics()}
          onDismiss={() => setError(null)}
        />
      ) : null}

      {data ? (
        <>
          {/* 4 KPIs ejecutivos */}
          <section
            aria-label="Indicadores clave"
            className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4"
          >
            <article className="rounded-xl border border-emerald-500/40 bg-emerald-950/20 p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-emerald-200">
                  Ahorro CESVI
                </p>
                <TrendingDown
                  className="h-4 w-4 text-emerald-400"
                  aria-hidden="true"
                />
              </div>
              <p
                data-testid="finops-ahorro-total"
                className="mt-1 text-2xl font-bold tabular-nums text-emerald-300"
              >
                {formatArs(data.total_ahorro_sobreprecio_ars, { decimals: 0 })}
              </p>
              <p className="mt-1 text-xs text-emerald-200/80">
                {data.porcentaje_ahorro_promedio}% ahorro promedio sobre taller
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-slate-400">
                  Costo IA diario
                </p>
                <DollarSign className="h-4 w-4 text-sky-400" aria-hidden="true" />
              </div>
              <p className="text-lg font-bold tabular-nums text-white">
                {formatUsd(data.daily_ai_cost_usd, 4)} /{" "}
                {formatUsd(data.daily_budget_usd, 2)}
              </p>
              <div className="space-y-1">
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-900">
                  <div
                    className="h-full rounded-full bg-sky-400"
                    style={{ width: `${dailyBudgetPct}%` }}
                  />
                </div>
                <p className="text-[11px] text-slate-400">
                  Tope: {formatUsd(data.max_cost_per_claim_usd, 3)}/caso
                </p>
              </div>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-slate-400">
                  Alertas antifraude
                </p>
                <ShieldAlert
                  className="h-4 w-4 text-rose-400"
                  aria-hidden="true"
                />
              </div>
              <p className="mt-1 text-2xl font-bold tabular-nums text-rose-300">
                {data.fraud_alerts_count}
              </p>
              <p className="mt-1 font-mono text-xs text-amber-300">
                pgvector máx: {maxCosine.toFixed(4)}
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-slate-400">
                  Circuit Breaker
                </p>
                <Activity
                  className="h-4 w-4 text-emerald-400"
                  aria-hidden="true"
                />
              </div>
              <p className="mt-1.5">
                <span
                  data-testid="finops-circuit-breaker"
                  className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-bold ${
                    data.circuit_breaker_state === "CLOSED"
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : "border-rose-500/50 bg-rose-500/20 text-rose-200"
                  }`}
                >
                  {data.circuit_breaker_state === "CLOSED"
                    ? "CLOSED · Operativo"
                    : "OPEN · Failover"}
                </span>
              </p>
              <p className="mt-1.5 text-xs text-slate-400">
                DLQ (<code>dlq:vlm_failed</code>):{" "}
                <strong className="text-slate-200">
                  {data.dlq_vlm_failed_count}
                </strong>
              </p>
            </article>
          </section>

          {/* 3 Pestañas de Telemetría */}
          <section className="rounded-xl border border-slate-800 bg-[#111827]">
            <div
              role="tablist"
              aria-label="Secciones de telemetría FinOps"
              className="ui-tablist px-3 pt-1"
            >
              <button
                id="finops-tab-costs"
                type="button"
                role="tab"
                aria-selected={activeTab === "costs"}
                onClick={() => setActiveTab("costs")}
                className="ui-tab"
              >
                Costos y VLM
              </button>
              <button
                id="finops-tab-antifraud"
                type="button"
                role="tab"
                aria-selected={activeTab === "antifraud"}
                onClick={() => setActiveTab("antifraud")}
                className="ui-tab"
              >
                Antifraude y Riesgos
              </button>
              <button
                id="finops-tab-sla"
                type="button"
                role="tab"
                aria-selected={activeTab === "sla"}
                onClick={() => setActiveTab("sla")}
                className="ui-tab"
              >
                SLA Art. 56
              </button>
              <button
                id="finops-tab-dlq"
                type="button"
                role="tab"
                aria-selected={activeTab === "dlq"}
                onClick={() => setActiveTab("dlq")}
                className="ui-tab inline-flex items-center gap-1.5"
              >
                <span>Cola DLQ</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums ${
                    (dlqData?.total ?? data.dlq_vlm_failed_count) > 0
                      ? "bg-rose-500/20 text-rose-200"
                      : "bg-slate-800 text-slate-300"
                  }`}
                >
                  {dlqData?.total ?? data.dlq_vlm_failed_count}
                </span>
              </button>
            </div>

            <div className="p-4">
              {activeTab === "costs" ? (
                <div
                  role="tabpanel"
                  aria-labelledby="finops-tab-costs"
                  className="space-y-4"
                >
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                      <div className="flex items-center justify-between text-xs text-slate-400">
                        <span>Tokens totales</span>
                        <BarChart3 className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                      </div>
                      <p className="mt-1 text-lg font-bold tabular-nums text-white">
                        {data.total_tokens.toLocaleString("es-AR")} tok
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-400">
                        {formatUsd(data.total_ai_cost_usd, 4)} · Prompt{" "}
                        {data.total_prompt_tokens.toLocaleString("es-AR")} / Comp.{" "}
                        {data.total_completion_tokens.toLocaleString("es-AR")}
                      </p>
                    </div>

                    <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                      <p className="text-xs text-slate-400">
                        Latencia media y ejecuciones
                      </p>
                      <p className="mt-1 text-lg font-bold tabular-nums text-sky-300">
                        {data.avg_latency_ms} ms
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-400">
                        {data.ai_analyses_count} análisis · Promedio{" "}
                        {formatUsd(data.avg_ai_cost_per_analysis_usd, 4)}
                      </p>
                    </div>

                    <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                      <p className="text-xs text-slate-400">
                        Homologado CESVI vs Taller
                      </p>
                      <p className="mt-1 text-lg font-bold tabular-nums text-white">
                        {formatArs(data.total_baremo_cesvi_ars, { decimals: 0 })}
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-400">
                        Taller:{" "}
                        {formatArs(data.total_presupuesto_taller_ars, {
                          decimals: 0,
                        })}{" "}
                        · Neto:{" "}
                        <span
                          className="text-sky-300"
                          title="Incluye indemnización por suma asegurada en casos de Destrucción Total (≥ 80%)"
                        >
                          {formatArs(data.total_indemnizacion_neta_ars, {
                            decimals: 0,
                          })}
                        </span>
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                    <span>
                      Motor activo (<code>LLM_BACKEND</code>):{" "}
                      <strong className="font-mono text-sky-300">
                        {data.active_llm_backend}
                      </strong>
                    </span>
                    <span>
                      Última lectura: {formatDateTimeAr(data.generated_at_utc)}
                    </span>
                  </div>

                  <div
                    tabIndex={0}
                    role="region"
                    aria-label="Desglose por Tier y Proveedor VLM"
                    className="table-wrapper responsive-table"
                  >
                    <table className="text-left text-xs">
                      <thead className="bg-[#0b1120] uppercase tracking-wider text-slate-400">
                        <tr>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Tier / Motor
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Análisis
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Tokens
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Costo USD
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Latencia
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/80">
                        {data.tier_breakdown.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-3 py-4 text-slate-400">
                              Sin ejecuciones VLM registradas aún.
                            </td>
                          </tr>
                        ) : (
                          data.tier_breakdown.map((tier) => (
                            <tr key={tier.vlm_model_tier}>
                              <th
                                scope="row"
                                className="px-3 py-2.5 font-medium text-slate-100"
                                title={
                                  tier.vlm_model_tier === "TIER_2_PRO_V25"
                                    ? "Agrupa escalamientos de alta complejidad (modelo actual: gemini-3.5-flash-lite; registros históricos pueden reflejar tarifas previas del tier)."
                                    : undefined
                                }
                              >
                                {VLM_TIER_LABELS[tier.vlm_model_tier] ??
                                  tier.vlm_model_tier}
                              </th>
                              <td data-label="Análisis" className="px-3 py-2.5 tabular-nums">
                                {tier.analyses_count}
                              </td>
                              <td data-label="Tokens" className="px-3 py-2.5 tabular-nums">
                                {tier.total_tokens.toLocaleString("es-AR")}
                              </td>
                              <td
                                data-label="Costo USD"
                                className="px-3 py-2.5 font-mono tabular-nums text-sky-300"
                              >
                                {formatUsd(tier.estimated_cost_usd, 4)}
                              </td>
                              <td data-label="Latencia" className="px-3 py-2.5 tabular-nums">
                                {tier.avg_latency_ms} ms
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : activeTab === "antifraud" ? (
                <div
                  role="tabpanel"
                  aria-labelledby="finops-tab-antifraud"
                  className="space-y-4"
                >
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-rose-500/40 bg-rose-950/25 p-3">
                      <p className="text-xs text-slate-300">Alertas Fraude EXC-03</p>
                      <p className="mt-1 text-xl font-bold tabular-nums text-rose-300">
                        {data.fraud_alerts_count}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                      <p className="text-xs text-slate-300">Similitud Máx. pgvector</p>
                      <p className="mt-1 font-mono text-xl font-bold tabular-nums text-amber-300">
                        {maxCosine.toFixed(4)}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                      <p className="text-xs text-slate-300">Alertas EXIF (EXC-02)</p>
                      <p className="mt-1 text-xl font-bold tabular-nums text-amber-200">
                        {data.exif_alerts_count}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                      <p className="text-xs text-slate-300">Destrucción Total ≥ 80%</p>
                      <p className="mt-1 text-xl font-bold tabular-nums text-orange-300">
                        {data.total_loss_claims_count}
                      </p>
                    </div>
                  </div>

                  <div>
                    <p className="mb-2 text-xs font-medium text-slate-400">
                      Distribución por estado ({data.total_claims} siniestros)
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {Object.entries(data.claims_by_status).map(
                        ([estado, count]) => (
                          <span
                            key={estado}
                            className="rounded-md border border-slate-700 bg-[#0b1120] px-2.5 py-1 text-xs text-slate-200"
                          >
                            {CLAIM_STATUS_LABELS[estado as SiniestroEstado] ??
                              estado}
                            : <strong className="text-sky-300">{count}</strong>
                          </span>
                        ),
                      )}
                    </div>
                  </div>
                </div>
              ) : activeTab === "sla" ? (
                <div
                  role="tabpanel"
                  aria-labelledby="finops-tab-sla"
                  className="space-y-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                    <span className="flex items-center gap-1.5 font-medium text-slate-200">
                      <Clock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                      <span>Semáforo Art. 56 Ley 17.418</span>
                    </span>
                    <span>Plazo legal: 30 días</span>
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    {SLA_ORDER.map((status) => (
                      <div
                        key={status}
                        className={`rounded-xl border p-3 ${getSlaCardPalette(status)}`}
                      >
                        <p className="text-xs font-medium">
                          {SLA_SEMAPHORE_LABELS[status]}
                        </p>
                        <p className="mt-1 text-2xl font-bold tabular-nums">
                          {data.sla_art56_summary[status] ?? 0}
                        </p>
                      </div>
                    ))}
                  </div>

                  <div
                    tabIndex={0}
                    role="region"
                    aria-label="Expedientes urgentes de SLA"
                    className="table-wrapper responsive-table"
                  >
                    <table className="text-left text-xs">
                      <thead className="bg-[#0b1120] uppercase tracking-wider text-slate-400">
                        <tr>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Siniestro
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Estado
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Vencimiento Art. 56
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Semáforo
                          </th>
                          <th
                            scope="col"
                            className="border-b border-slate-800 px-3 py-2.5 text-right"
                          >
                            Acción
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/80">
                        {data.sla_urgent_claims.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-3 py-4 text-slate-400">
                              Sin expedientes abiertos pendientes de SLA.
                            </td>
                          </tr>
                        ) : (
                          data.sla_urgent_claims.map((item) => (
                            <tr
                              key={item.claim_id}
                              className="hover:bg-slate-900/50"
                            >
                              <th
                                scope="row"
                                className="px-3 py-2.5 font-mono font-semibold text-sky-300"
                              >
                                {item.numero_siniestro}
                              </th>
                              <td
                                data-label="Estado"
                                className="px-3 py-2.5 text-slate-200"
                              >
                                {CLAIM_STATUS_LABELS[item.estado]}
                              </td>
                              <td
                                data-label="Vencimiento"
                                className="px-3 py-2.5 tabular-nums"
                              >
                                {formatDateAr(item.sla_vencimiento_art56)}
                              </td>
                              <td data-label="Semáforo" className="px-3 py-2.5">
                                <span
                                  className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${getSlaCardPalette(
                                    item.semaforo,
                                  )}`}
                                >
                                  {item.dias_restantes}d ·{" "}
                                  {SLA_SEMAPHORE_LABELS[item.semaforo]}
                                </span>
                              </td>
                              <td
                                data-label="Acción"
                                className="px-3 py-2.5 text-right"
                              >
                                <button
                                  type="button"
                                  onClick={() => onOpenConsole(item.claim_id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25"
                                >
                                  <FileSearch
                                    className="h-3.5 w-3.5"
                                    aria-hidden="true"
                                  />
                                  <span>Auditar</span>
                                </button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div
                  role="tabpanel"
                  aria-labelledby="finops-tab-dlq"
                  className="space-y-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                    <span className="flex items-center gap-1.5 font-medium text-slate-200">
                      <ShieldAlert className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                      <span>
                        Incidentes pendientes en cola{" "}
                        <code className="text-sky-300">dlq:vlm_failed</code>
                      </span>
                    </span>
                    <span>
                      Circuit Breaker:{" "}
                      <strong
                        className={
                          (dlqData?.circuit_breaker_state ?? data.circuit_breaker_state) ===
                          "CLOSED"
                            ? "text-emerald-300"
                            : "text-rose-300"
                        }
                      >
                        {dlqData?.circuit_breaker_state ?? data.circuit_breaker_state}
                      </strong>
                    </span>
                  </div>

                  {dlqFeedback ? (
                    <div
                      role="status"
                      className="rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200"
                    >
                      {dlqFeedback}
                    </div>
                  ) : null}

                  <div
                    tabIndex={0}
                    role="region"
                    aria-label="Incidentes en cola DLQ vlm_failed"
                    className="table-wrapper responsive-table"
                  >
                    <table className="text-left text-xs">
                      <thead className="bg-[#0b1120] uppercase tracking-wider text-slate-400">
                        <tr>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Siniestro
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Estado
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Backend / Tier
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Código y motivo
                          </th>
                          <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                            Falla UTC
                          </th>
                          <th
                            scope="col"
                            className="border-b border-slate-800 px-3 py-2.5 text-right"
                          >
                            Acciones
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/80">
                        {!dlqData || dlqData.items.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="px-3 py-4 text-slate-400">
                              Sin incidentes pendientes en <code>dlq:vlm_failed</code>.
                            </td>
                          </tr>
                        ) : (
                          dlqData.items.map((item) => {
                            const isRowRetrying = retryingClaimId === item.claim_id;
                            return (
                              <tr key={item.dlq_id} className="hover:bg-slate-900/50">
                                <th
                                  scope="row"
                                  className="px-3 py-2.5 font-mono font-semibold text-sky-300"
                                >
                                  {item.numero_siniestro}
                                </th>
                                <td
                                  data-label="Estado"
                                  className="px-3 py-2.5 text-slate-200"
                                >
                                  {item.claim_estado
                                    ? CLAIM_STATUS_LABELS[item.claim_estado]
                                    : "—"}
                                </td>
                                <td
                                  data-label="Backend / Tier"
                                  className="px-3 py-2.5 font-mono text-slate-300"
                                >
                                  {item.backend} · {item.tier}
                                </td>
                                <td
                                  data-label="Código y motivo"
                                  className="px-3 py-2.5 text-slate-200"
                                >
                                  <span className="inline-flex rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-rose-200">
                                    {item.error_code}
                                  </span>
                                  <span className="ml-2 text-slate-300">{item.reason}</span>
                                </td>
                                <td
                                  data-label="Falla UTC"
                                  className="px-3 py-2.5 tabular-nums text-slate-300"
                                >
                                  {formatDateTimeAr(item.failed_at_utc)}
                                </td>
                                <td
                                  data-label="Acciones"
                                  className="px-3 py-2.5 text-right"
                                >
                                  <div className="inline-flex items-center justify-end gap-2">
                                    <button
                                      type="button"
                                      disabled={Boolean(retryingClaimId)}
                                      onClick={() => void handleRetryDlqClaim(item.claim_id)}
                                      className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-emerald-500/45 bg-emerald-500/15 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-50"
                                    >
                                      <RefreshCw
                                        className={`h-3.5 w-3.5 ${
                                          isRowRetrying ? "animate-spin" : ""
                                        }`}
                                        aria-hidden="true"
                                      />
                                      <span>
                                        {isRowRetrying ? "Reintentando..." : "Reintentar"}
                                      </span>
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => onOpenConsole(item.claim_id)}
                                      className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25"
                                    >
                                      <FileSearch
                                        className="h-3.5 w-3.5"
                                        aria-hidden="true"
                                      />
                                      <span>Auditar</span>
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          </section>
        </>
      ) : isLoading ? (
        <div className="h-64 animate-pulse rounded-xl border border-slate-800 bg-slate-900/70" />
      ) : null}
    </div>
  );
}
