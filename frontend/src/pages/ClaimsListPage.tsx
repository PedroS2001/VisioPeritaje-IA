import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertOctagon,
  Camera,
  Clock,
  FileSearch,
  Filter,
  Flame,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";

import { ApiClientError, listClaims } from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import {
  CLAIM_STATUS_LABELS,
  computeSlaSemaphoreFromDays,
  formatArs,
  formatDateAr,
  SLA_SEMAPHORE_LABELS,
  type ClaimSummaryResponse,
  type SiniestroEstado,
  type SlaSemaphoreStatus,
  type UserRole,
} from "../types/domain";

type QuickFilter = "ALL" | "FRAUD" | "TOTAL_LOSS" | "SLA_CRITICAL" | "EXIF";

interface ClaimsListPageProps {
  userRole: UserRole;
  onOpenConsole: (claimId: string) => void;
  onOpenCapture: (claimId?: string) => void;
}

const ALL_STATUSES: SiniestroEstado[] = [
  "BORRADOR",
  "EVIDENCIA_CARGADA",
  "EN_ANALISIS_IA",
  "PENDIENTE_AUDITORIA_HUMANA",
  "BLOQUEADO_ANTIFRAUDE",
  "DESTRUCCION_TOTAL",
  "DERIVADO_PERITAJE_MANUAL",
  "LIQUIDADO_OFICIAL",
  "RECHAZADO",
];

function getStatusBadgeClass(estado: SiniestroEstado): string {
  switch (estado) {
    case "LIQUIDADO_OFICIAL":
      return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    case "PENDIENTE_AUDITORIA_HUMANA":
      return "border-sky-500/40 bg-sky-500/15 text-sky-300";
    case "BLOQUEADO_ANTIFRAUDE":
    case "RECHAZADO":
      return "border-rose-500/45 bg-rose-500/15 text-rose-300";
    case "DESTRUCCION_TOTAL":
      return "border-orange-500/45 bg-orange-500/15 text-orange-300";
    case "DERIVADO_PERITAJE_MANUAL":
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    default:
      return "border-slate-700 bg-slate-800 text-slate-300";
  }
}

function getSlaBadgeClass(semaforo: SlaSemaphoreStatus): string {
  switch (semaforo) {
    case "VERDE":
      return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    case "AMARILLO":
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    case "ROJO":
    case "VENCIDO":
      return "border-rose-500/45 bg-rose-500/15 text-rose-300";
  }
}

export function ClaimsListPage({
  userRole,
  onOpenConsole,
  onOpenCapture,
}: ClaimsListPageProps) {
  const [claims, setClaims] = useState<ClaimSummaryResponse[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [statusFilter, setStatusFilter] = useState<SiniestroEstado | "">("");
  const [quickFilter, setQuickFilter] = useState<QuickFilter>("ALL");
  const controllerRef = useRef<AbortController | null>(null);

  const loadClaims = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const response = await listClaims({ signal: controller.signal });
      if (controllerRef.current === controller) {
        setClaims(response.data.items);
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "No fue posible recuperar la bandeja de siniestros.",
              { code: "CLAIMS_FETCH_ERROR" },
            ),
          );
        }
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsLoading(false);
        controllerRef.current = null;
      }
    }
  }, []);

  useEffect(() => {
    void loadClaims();
    return () => {
      controllerRef.current?.abort();
    };
  }, [loadClaims]);

  const kpis = useMemo(() => {
    const slaCritical = claims.filter(
      (c) =>
        c.estado !== "LIQUIDADO_OFICIAL" &&
        c.estado !== "RECHAZADO" &&
        c.sla_dias_restantes <= 10,
    ).length;
    const fraudCount = claims.filter((c) => c.flag_sospecha_fraude).length;
    const totalLossCount = claims.filter((c) => c.flag_destruccion_total).length;
    return {
      total: claims.length,
      slaCritical,
      fraudCount,
      totalLossCount,
    };
  }, [claims]);

  const filteredClaims = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return claims.filter((claim) => {
      if (statusFilter && claim.estado !== statusFilter) {
        return false;
      }
      if (quickFilter === "FRAUD" && !claim.flag_sospecha_fraude) {
        return false;
      }
      if (quickFilter === "TOTAL_LOSS" && !claim.flag_destruccion_total) {
        return false;
      }
      if (quickFilter === "EXIF" && !claim.flag_alerta_exif) {
        return false;
      }
      if (
        quickFilter === "SLA_CRITICAL" &&
        (claim.estado === "LIQUIDADO_OFICIAL" ||
          claim.estado === "RECHAZADO" ||
          claim.sla_dias_restantes > 10)
      ) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        claim.numero_siniestro.toLowerCase().includes(q) ||
        claim.patente.toLowerCase().includes(q) ||
        claim.vehiculo_descripcion.toLowerCase().includes(q) ||
        claim.numero_poliza.toLowerCase().includes(q)
      );
    });
  }, [claims, searchTerm, statusFilter, quickFilter]);

  const canCapture = userRole === "TALLER" || userRole === "PERITO_AUDITOR";

  return (
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-slate-800 bg-[#111827] p-5 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white sm:text-2xl">
            Bandeja de Siniestros &amp; Semáforo SLA Art. 56
          </h1>
          <p className="mt-1 text-sm text-slate-300">
            Control de plazos legales de 30 días (Ley 17.418), alertas antifraude{" "}
            <code className="rounded bg-slate-900 px-1.5 py-0.5 text-xs text-sky-300">
              pgvector
            </code>{" "}
            y desvíos contra baremo oficial CESVI.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadClaims()}
            disabled={isLoading}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-100 transition-colors hover:bg-slate-700 disabled:opacity-60"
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
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cancelar</span>
            </button>
          ) : null}

          {canCapture ? (
            <button
              type="button"
              onClick={() => onOpenCapture()}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>Nuevo Siniestro / Captura</span>
            </button>
          ) : null}
        </div>
      </section>

      <section aria-label="Indicadores de bandeja" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400">Expedientes Visibles</p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-white">{kpis.total}</p>
          <p className="mt-1 text-[11px] text-slate-400">Aislamiento multi-tenant RLS</p>
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-medium text-slate-400">SLA Crítico (≤ 10d)</p>
            <Clock className="h-4 w-4 text-amber-400" aria-hidden="true" />
          </div>
          <p className="mt-1 text-2xl font-bold tabular-nums text-amber-300">
            {kpis.slaCritical}
          </p>
          <p className="mt-1 text-[11px] text-slate-400">Art. 56 Ley 17.418</p>
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-medium text-slate-400">Alertas Fraude pgvector</p>
            <ShieldAlert className="h-4 w-4 text-rose-400" aria-hidden="true" />
          </div>
          <p className="mt-1 text-2xl font-bold tabular-nums text-rose-300">
            {kpis.fraudCount}
          </p>
          <p className="mt-1 text-[11px] text-slate-400">Similitud coseno ≥ 0.88</p>
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-medium text-slate-400">Destrucción Total</p>
            <Flame className="h-4 w-4 text-orange-400" aria-hidden="true" />
          </div>
          <p className="mt-1 text-2xl font-bold tabular-nums text-orange-300">
            {kpis.totalLossCount}
          </p>
          <p className="mt-1 text-[11px] text-slate-400">Umbral ≥ 80,00% (EXC-07)</p>
        </article>
      </section>

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadClaims()}
          onDismiss={() => setError(null)}
        />
      ) : null}

      <section
        aria-label="Filtros de siniestros"
        className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3"
      >
        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="relative md:col-span-7">
            <label htmlFor="claims-search" className="visually-hidden">
              Buscar por siniestro, patente, vehículo o póliza
            </label>
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
              aria-hidden="true"
            />
            <input
              id="claims-search"
              type="search"
              enterKeyHint="search"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Buscar por N° siniestro (#2026-088412), patente (AF-324-KP), vehículo o póliza…"
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] py-2.5 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
          </div>

          <div className="md:col-span-5">
            <label htmlFor="claims-status-filter" className="visually-hidden">
              Filtrar por estado del siniestro
            </label>
            <div className="relative flex items-center">
              <Filter
                className="pointer-events-none absolute left-3 h-4 w-4 text-slate-400"
                aria-hidden="true"
              />
              <select
                id="claims-status-filter"
                value={statusFilter}
                onChange={(e) =>
                  setStatusFilter(e.target.value as SiniestroEstado | "")
                }
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] py-2.5 pl-9 pr-3 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
              >
                <option value="">Todos los estados ({claims.length})</option>
                {ALL_STATUSES.map((st) => (
                  <option key={st} value={st}>
                    {CLAIM_STATUS_LABELS[st]}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(
            [
              { id: "ALL", label: "Todos" },
              { id: "FRAUD", label: "Fraude pgvector (EXC-03)" },
              { id: "TOTAL_LOSS", label: "Destrucción Total ≥ 80%" },
              { id: "SLA_CRITICAL", label: "SLA ≤ 10 días" },
              { id: "EXIF", label: "Alerta EXIF" },
            ] as const
          ).map((chip) => {
            const active = quickFilter === chip.id;
            return (
              <button
                key={chip.id}
                type="button"
                aria-pressed={active}
                onClick={() => setQuickFilter(chip.id)}
                className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "border-sky-500/50 bg-sky-500/20 text-sky-200"
                    : "border-slate-700 bg-[#0b1120] text-slate-300 hover:border-slate-600 hover:text-white"
                }`}
              >
                {chip.label}
              </button>
            );
          })}

          {searchTerm || statusFilter || quickFilter !== "ALL" ? (
            <button
              type="button"
              onClick={() => {
                setSearchTerm("");
                setStatusFilter("");
                setQuickFilter("ALL");
              }}
              className="ml-auto text-xs font-medium text-sky-300 hover:text-sky-200"
            >
              Limpiar filtros
            </button>
          ) : null}
        </div>
      </section>

      <section className="rounded-xl border border-slate-800 bg-[#111827] p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 id="claims-table-heading" className="text-sm font-semibold text-slate-100">
            Expedientes de Siniestros ({filteredClaims.length})
          </h2>
          <span className="text-xs text-slate-400">
            Cálculo determinístico en <code>Decimal</code> (ARS)
          </span>
        </div>

        {isLoading && claims.length === 0 ? (
          <div className="space-y-3 py-6">
            {[1, 2, 3].map((row) => (
              <div
                key={row}
                className="h-16 animate-pulse rounded-lg border border-slate-800 bg-slate-900/70"
              />
            ))}
          </div>
        ) : filteredClaims.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-8 text-center">
            <AlertOctagon
              className="mx-auto h-8 w-8 text-slate-500"
              aria-hidden="true"
            />
            <p className="mt-2 text-sm font-medium text-slate-200">
              No hay siniestros que coincidan con los filtros actuales
            </p>
            <p className="mt-1 text-xs text-slate-400">
              Ajuste la búsqueda o capture un nuevo siniestro desde el asistente móvil.
            </p>
          </div>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-labelledby="claims-table-heading"
            className="table-wrapper responsive-table"
          >
            <table className="text-left text-sm">
              <thead className="bg-[#0b1120] text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <tr>
                  <th scope="col" className="border-b border-slate-800 px-3 py-3">
                    Siniestro &amp; Vehículo
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-3">
                    Estado
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-3">
                    Semáforo SLA Art. 56
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-3">
                    Comparativa CESVI (ARS)
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-3">
                    Alertas
                  </th>
                  <th
                    scope="col"
                    className="border-b border-slate-800 px-3 py-3 text-right"
                  >
                    Acciones
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {filteredClaims.map((claim) => {
                  const semaforo = computeSlaSemaphoreFromDays(
                    claim.sla_dias_restantes,
                  );
                  const isClosed =
                    claim.estado === "LIQUIDADO_OFICIAL" ||
                    claim.estado === "RECHAZADO";
                  return (
                    <tr
                      key={claim.id}
                      data-testid={`claim-row-${claim.numero_siniestro}`}
                      className="transition-colors hover:bg-slate-900/50"
                    >
                      <th
                        scope="row"
                        className="px-3 py-3.5 align-top font-normal text-slate-100"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-sm font-semibold text-sky-300">
                            {claim.numero_siniestro}
                          </span>
                          <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] text-slate-200">
                            {claim.patente}
                          </span>
                        </div>
                        <p className="mt-1 text-xs font-medium text-slate-200">
                          {claim.vehiculo_descripcion}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          Póliza {claim.numero_poliza} · Denuncia{" "}
                          {formatDateAr(claim.fecha_denuncia)}
                        </p>
                      </th>

                      <td data-label="Estado" className="px-3 py-3.5 align-top">
                        <span
                          className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${getStatusBadgeClass(
                            claim.estado,
                          )}`}
                        >
                          {CLAIM_STATUS_LABELS[claim.estado]}
                        </span>
                      </td>

                      <td data-label="SLA Art. 56" className="px-3 py-3.5 align-top">
                        {isClosed ? (
                          <span className="inline-flex rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
                            Resuelto · {formatDateAr(claim.sla_vencimiento_art56)}
                          </span>
                        ) : (
                          <div className="space-y-1">
                            <span
                              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold tabular-nums ${getSlaBadgeClass(
                                semaforo,
                              )}`}
                            >
                              <span>
                                {claim.sla_dias_restantes}d ·{" "}
                                {SLA_SEMAPHORE_LABELS[semaforo]}
                              </span>
                            </span>
                            <p className="text-[11px] text-slate-400">
                              Vence {formatDateAr(claim.sla_vencimiento_art56)}
                            </p>
                          </div>
                        )}
                      </td>

                      <td
                        data-label="Financiero"
                        className="px-3 py-3.5 align-top text-xs tabular-nums"
                      >
                        <div className="space-y-0.5">
                          <p className="text-slate-300">
                            Taller:{" "}
                            <strong className="text-slate-100">
                              {formatArs(claim.total_presupuestado, { decimals: 0 })}
                            </strong>
                          </p>
                          <p className="text-sky-300">
                            CESVI:{" "}
                            <strong>
                              {formatArs(claim.total_baremo_cesvi, { decimals: 0 })}
                            </strong>
                          </p>
                          <p className="text-emerald-300">
                            Neto:{" "}
                            <strong>
                              {formatArs(claim.monto_a_indemnizar_neto, { decimals: 0 })}
                            </strong>
                          </p>
                        </div>
                      </td>

                      <td data-label="Alertas" className="px-3 py-3.5 align-top">
                        <div className="flex flex-wrap gap-1.5">
                          {claim.flag_sospecha_fraude ? (
                            <span className="rounded border border-rose-500/45 bg-rose-500/15 px-2 py-0.5 text-[11px] font-semibold text-rose-300">
                              Fraude EXC-03
                            </span>
                          ) : null}
                          {claim.flag_destruccion_total ? (
                            <span className="rounded border border-orange-500/45 bg-orange-500/15 px-2 py-0.5 text-[11px] font-semibold text-orange-300">
                              DT ≥ 80%
                            </span>
                          ) : null}
                          {claim.flag_alerta_exif ? (
                            <span className="rounded border border-amber-500/45 bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                              EXIF
                            </span>
                          ) : null}
                          {!claim.flag_sospecha_fraude &&
                          !claim.flag_destruccion_total &&
                          !claim.flag_alerta_exif ? (
                            <span className="text-xs text-slate-500">Sin alertas</span>
                          ) : null}
                        </div>
                      </td>

                      <td
                        data-label="Acciones"
                        className="px-3 py-3.5 align-top text-right"
                      >
                        <div className="flex flex-wrap justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => onOpenConsole(claim.id)}
                            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25"
                          >
                            <FileSearch className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Consola Perito</span>
                          </button>
                          {canCapture ? (
                            <button
                              type="button"
                              onClick={() => onOpenCapture(claim.id)}
                              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-slate-700"
                            >
                              <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Fotos</span>
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
