import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Clock,
  Cpu,
  DollarSign,
  FileSearch,
  Lock,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  X,
} from "lucide-react";

import { ApiClientError, fetchFinOpsAnalytics } from "../api/client";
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
  type FinOpsAnalyticsResponse,
  type SiniestroEstado,
  type SlaSemaphoreStatus,
  type UserRole,
} from "../types/domain";

interface FinOpsDashboardPageProps {
  userRole: UserRole;
  onOpenConsole: (claimId: string) => void;
}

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
  const [isLoading, setIsLoading] = useState<boolean>(userRole !== "TALLER");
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
      const res = await fetchFinOpsAnalytics(controller.signal);
      if (controllerRef.current === controller) {
        setData(res.data);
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
          <h1>Tablero FinOps &amp; Antifraude Restringido por RBAC</h1>
        </div>
        <p className="text-xs text-amber-100/90">
          Las métricas de tokenomics, ahorros CESVI, Circuit Breaker y alertas{" "}
          <code>pgvector</code> están reservadas exclusivamente para los roles{" "}
          <strong>PERITO_AUDITOR</strong> y <strong>GERENTE_ANTIFRAUDE</strong>.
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
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-slate-800 bg-[#111827] p-5 sm:flex-row sm:items-center">
        <div>
          <span className="rounded-md border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 text-xs font-semibold text-sky-300">
            Telemetría Operativa, FinOps &amp; Antifraude
          </span>
          <h1 className="mt-2 text-xl font-semibold tracking-tight text-white sm:text-2xl">
            Dashboard FinOps, Estrategia Local-Ready &amp; SLA Art. 56
          </h1>
          <p className="mt-1 text-sm text-slate-300">
            Consumo de tokens/USD, ahorros determinísticos por baremo CESVI, estado del Circuit
            Breaker Redis y vencimientos legales.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isLoading}
            onClick={() => void loadAnalytics()}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-60"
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
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs font-medium text-rose-200"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cancelar</span>
            </button>
          ) : null}
        </div>
      </section>

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadAnalytics()}
          onDismiss={() => setError(null)}
        />
      ) : null}

      {data ? (
        <>
          {/* Cabecera Operativa IA */}
          <section
            aria-label="Estado del proveedor IA y resiliencia"
            className="grid grid-cols-1 gap-4 lg:grid-cols-3"
          >
            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  <Cpu className="h-4 w-4 text-sky-400" aria-hidden="true" />
                  <span>Proveedor VLM Activo</span>
                </span>
                <span className="rounded-full border border-sky-500/40 bg-sky-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-sky-200">
                  {data.active_llm_backend}
                </span>
              </div>
              <p className="text-base font-semibold text-white">{providerDisplay}</p>
              <p className="text-xs text-slate-400">
                Patrón Strategy Local-Ready (conmutable vía <code>LLM_BACKEND</code> sin alterar
                liquidación).
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  <Activity className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                  <span>Circuit Breaker &amp; DLQ</span>
                </span>
                <span
                  data-testid="finops-circuit-breaker"
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                    data.circuit_breaker_state === "CLOSED"
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : "border-rose-500/50 bg-rose-500/20 text-rose-200"
                  }`}
                >
                  {data.circuit_breaker_state === "CLOSED"
                    ? "CLOSED · Operativo"
                    : "OPEN · Failover / Manual"}
                </span>
              </div>
              <p className="text-base font-semibold tabular-nums text-white">
                Cola DLQ (<code>dlq:vlm_failed</code>): {data.dlq_vlm_failed_count}
              </p>
              <p className="text-xs text-slate-400">
                Corte automático tras 5 fallos consecutivos · Última lectura{" "}
                {formatDateTimeAr(data.generated_at_utc)}.
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  <DollarSign className="h-4 w-4 text-sky-400" aria-hidden="true" />
                  <span>Presupuesto Diario FinOps</span>
                </span>
                <span className="font-mono text-xs text-sky-300">
                  Tope: {formatUsd(data.max_cost_per_claim_usd, 3)}/caso
                </span>
              </div>
              <p className="text-base font-semibold tabular-nums text-white">
                {formatUsd(data.daily_ai_cost_usd, 4)} / {formatUsd(data.daily_budget_usd, 2)}
              </p>
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-900">
                <div
                  className="h-full rounded-full bg-sky-400"
                  style={{ width: `${dailyBudgetPct}%` }}
                />
              </div>
            </article>
          </section>

          {/* KPIs FinOps & Ahorro CESVI */}
          <section
            aria-label="Métricas económicas y de tokens"
            className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
          >
            <article className="rounded-xl border border-emerald-500/40 bg-emerald-950/20 p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-emerald-200">
                  Ahorro en Sobreprecios CESVI
                </p>
                <TrendingDown className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              </div>
              <p
                data-testid="finops-ahorro-total"
                className="mt-1.5 text-2xl font-bold tabular-nums text-emerald-300"
              >
                {formatArs(data.total_ahorro_sobreprecio_ars, { decimals: 0 })}
              </p>
              <p className="mt-1 text-xs text-emerald-200/80">
                {data.porcentaje_ahorro_promedio}% de ahorro promedio sobre talleres
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
              <p className="text-xs font-medium text-slate-400">
                Homologado CESVI vs. Taller
              </p>
              <p className="mt-1.5 text-xl font-bold tabular-nums text-white">
                {formatArs(data.total_baremo_cesvi_ars, { decimals: 0 })}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Taller: {formatArs(data.total_presupuesto_taller_ars, { decimals: 0 })} · Neto:{" "}
                <span className="text-sky-300">
                  {formatArs(data.total_indemnizacion_neta_ars, { decimals: 0 })}
                </span>
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-slate-400">Tokens &amp; Costo IA</p>
                <BarChart3 className="h-4 w-4 text-sky-400" aria-hidden="true" />
              </div>
              <p className="mt-1.5 text-2xl font-bold tabular-nums text-white">
                {data.total_tokens.toLocaleString("es-AR")} tok
              </p>
              <p className="mt-1 text-xs text-slate-400">
                {formatUsd(data.total_ai_cost_usd, 4)} total · Prompt{" "}
                {data.total_prompt_tokens.toLocaleString("es-AR")} / Comp.{" "}
                {data.total_completion_tokens.toLocaleString("es-AR")}
              </p>
            </article>

            <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
              <p className="text-xs font-medium text-slate-400">
                Latencia Media &amp; Análisis VLM
              </p>
              <p className="mt-1.5 text-2xl font-bold tabular-nums text-sky-300">
                {data.avg_latency_ms} ms
              </p>
              <p className="mt-1 text-xs text-slate-400">
                {data.ai_analyses_count} análisis ejecutados · Promedio{" "}
                {formatUsd(data.avg_ai_cost_per_analysis_usd, 4)}
              </p>
            </article>
          </section>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            {/* Desglose por Tier VLM */}
            <section className="rounded-xl border border-slate-800 bg-[#111827] p-4 xl:col-span-7 space-y-3">
              <h2
                id="tier-table-heading"
                className="text-sm font-semibold text-white"
              >
                Desglose por Tier / Proveedor VLM
              </h2>

              <div
                tabIndex={0}
                role="region"
                aria-labelledby="tier-table-heading"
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
            </section>

            {/* Panel Antifraude y Riesgos */}
            <section className="rounded-xl border border-slate-800 bg-[#111827] p-4 xl:col-span-5 space-y-4">
              <div className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-rose-400" aria-hidden="true" />
                <h2 className="text-sm font-semibold text-white">
                  Alertas Antifraude pgvector &amp; Riesgo
                </h2>
              </div>

              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="rounded-lg border border-rose-500/40 bg-rose-950/25 p-3">
                  <p className="text-slate-300">Alertas Fraude EXC-03</p>
                  <p className="mt-1 text-xl font-bold tabular-nums text-rose-300">
                    {data.fraud_alerts_count}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                  <p className="text-slate-300">Similitud Máx. pgvector</p>
                  <p className="mt-1 font-mono text-xl font-bold tabular-nums text-amber-300">
                    {maxCosine.toFixed(4)}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                  <p className="text-slate-300">Alertas EXIF (EXC-02)</p>
                  <p className="mt-1 text-xl font-bold tabular-nums text-amber-200">
                    {data.exif_alerts_count}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#0b1120] p-3">
                  <p className="text-slate-300">Destrucción Total ≥ 80%</p>
                  <p className="mt-1 text-xl font-bold tabular-nums text-orange-300">
                    {data.total_loss_claims_count}
                  </p>
                </div>
              </div>

              <div>
                <p className="mb-2 text-xs font-medium text-slate-400">
                  Distribución por Estado ({data.total_claims} siniestros)
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(data.claims_by_status).map(([estado, count]) => (
                    <span
                      key={estado}
                      className="rounded-md border border-slate-700 bg-[#0b1120] px-2.5 py-1 text-[11px] text-slate-200"
                    >
                      {CLAIM_STATUS_LABELS[estado as SiniestroEstado] ?? estado}:{" "}
                      <strong className="text-sky-300">{count}</strong>
                    </span>
                  ))}
                </div>
              </div>
            </section>
          </div>

          {/* Semáforo SLA Art. 56 y Siniestros Urgentes */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Clock className="h-4 w-4 text-amber-400" aria-hidden="true" />
                <h2
                  id="sla-urgent-heading"
                  className="text-sm font-semibold text-white"
                >
                  Semáforo SLA Art. 56 Ley 17.418 (Expedientes Abiertos)
                </h2>
              </div>
              <span className="text-xs text-slate-400">Plazo legal improrrogable: 30 días</span>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {SLA_ORDER.map((status) => (
                <div
                  key={status}
                  className={`rounded-xl border p-3 ${getSlaCardPalette(status)}`}
                >
                  <p className="text-xs font-medium">{SLA_SEMAPHORE_LABELS[status]}</p>
                  <p className="mt-1 text-2xl font-bold tabular-nums">
                    {data.sla_art56_summary[status] ?? 0}
                  </p>
                </div>
              ))}
            </div>

            <div
              tabIndex={0}
              role="region"
              aria-labelledby="sla-urgent-heading"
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
                      <tr key={item.claim_id} className="hover:bg-slate-900/50">
                        <th
                          scope="row"
                          className="px-3 py-2.5 font-mono font-semibold text-sky-300"
                        >
                          {item.numero_siniestro}
                        </th>
                        <td data-label="Estado" className="px-3 py-2.5 text-slate-200">
                          {CLAIM_STATUS_LABELS[item.estado]}
                        </td>
                        <td data-label="Vencimiento" className="px-3 py-2.5 tabular-nums">
                          {formatDateAr(item.sla_vencimiento_art56)}
                        </td>
                        <td data-label="Semáforo" className="px-3 py-2.5">
                          <span
                            className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${getSlaCardPalette(
                              item.semaforo,
                            )}`}
                          >
                            {item.dias_restantes}d · {SLA_SEMAPHORE_LABELS[item.semaforo]}
                          </span>
                        </td>
                        <td data-label="Acción" className="px-3 py-2.5 text-right">
                          <button
                            type="button"
                            onClick={() => onOpenConsole(item.claim_id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25"
                          >
                            <FileSearch className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Auditar</span>
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : isLoading ? (
        <div className="h-64 animate-pulse rounded-xl border border-slate-800 bg-slate-900/70" />
      ) : null}
    </div>
  );
}
