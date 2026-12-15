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
  ROLE_LABELS,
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
    const exifCount = claims.filter((c) => c.flag_alerta_exif).length;
    return {
      total: claims.length,
      slaCritical,
      fraudCount,
      totalLossCount,
      exifCount,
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
        claim.numero_poliza.toLowerCase().includes(q) ||
        Boolean(claim.taller_origen_nombre?.toLowerCase().includes(q)) ||
        Boolean(claim.taller_codigo?.toLowerCase().includes(q)) ||
        Boolean(claim.creado_por_nombre?.toLowerCase().includes(q))
      );
    });
  }, [claims, searchTerm, statusFilter, quickFilter]);

  const canCapture =
    userRole === "TALLER" ||
    userRole === "PERITO_AUDITOR" ||
    userRole === "GERENTE_ANTIFRAUDE";
  const isTaller = userRole === "TALLER";

  const visibleStatuses = useMemo(
    () =>
      isTaller
        ? ALL_STATUSES.filter((st) => st !== "BLOQUEADO_ANTIFRAUDE")
        : ALL_STATUSES,
    [isTaller],
  );

  const statTabs = [
    {
      id: "ALL" as const,
      label: "Todos",
      count: kpis.total,
      valueClass: "text-white",
      icon: null,
    },
    {
      id: "SLA_CRITICAL" as const,
      label: "SLA crítico (≤ 10d)",
      count: kpis.slaCritical,
      valueClass: "text-amber-300",
      icon: <Clock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />,
    },
    ...(!isTaller
      ? [
          {
            id: "FRAUD" as const,
            label: "Alerta fraude",
            count: kpis.fraudCount,
            valueClass: "text-rose-300",
            icon: (
              <ShieldAlert
                className="h-3.5 w-3.5 text-rose-400"
                aria-hidden="true"
              />
            ),
          },
        ]
      : []),
    {
      id: "TOTAL_LOSS" as const,
      label: "Destrucción total",
      count: kpis.totalLossCount,
      valueClass: "text-orange-300",
      icon: <Flame className="h-3.5 w-3.5 text-orange-400" aria-hidden="true" />,
    },
  ];

  const hasActiveFilters = Boolean(
    searchTerm || statusFilter || quickFilter !== "ALL",
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight text-white">
              Siniestros
            </h1>
            <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 text-[11px] font-medium text-slate-300">
              {ROLE_LABELS[userRole]}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            {userRole === "TALLER"
              ? "Seguimiento de tus expedientes, evidencias fotográficas y dictámenes recibidos."
              : userRole === "GERENTE_ANTIFRAUDE"
                ? "Supervisión antifraude (EXC-03), alertas EXIF y resolución de bloqueos."
                : "Bandeja multi-tenant de peritaje, auditoría CESVI y control de SLA Art. 56."}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadClaims()}
            disabled={isLoading}
            aria-label="Actualizar siniestros"
            title="Actualizar"
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 transition-colors hover:bg-slate-700 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
          </button>

          {isLoading ? (
            <button
              type="button"
              onClick={() => controllerRef.current?.abort()}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cancelar</span>
            </button>
          ) : null}

          {canCapture ? (
            <button
              type="button"
              onClick={() => onOpenCapture()}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-sky-500 px-3.5 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>Nuevo siniestro</span>
            </button>
          ) : null}
        </div>
      </div>

      {/* Stat-Tabs clicables: fusionan KPIs + filtros rápidos */}
      <section
        aria-label="Filtros por indicador"
        className="grid grid-cols-2 gap-2.5 sm:grid-cols-4"
      >
        {statTabs.map((tab) => {
          const active = quickFilter === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              aria-pressed={active}
              onClick={() =>
                setQuickFilter((prev) =>
                  prev === tab.id && tab.id !== "ALL" ? "ALL" : tab.id,
                )
              }
              className={`flex items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-left transition-colors ${
                active
                  ? "border-sky-500/60 bg-sky-500/10"
                  : "border-slate-800 bg-[#111827] hover:border-slate-700"
              }`}
            >
              <div className="min-w-0">
                <p className="truncate text-xs font-medium text-slate-400">
                  {tab.label}
                </p>
                <p
                  className={`mt-0.5 text-xl font-bold tabular-nums ${tab.valueClass}`}
                >
                  {tab.count}
                </p>
              </div>
              {tab.icon ? <div className="shrink-0">{tab.icon}</div> : null}
            </button>
          );
        })}
      </section>

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadClaims()}
          onDismiss={() => setError(null)}
        />
      ) : null}

      <section className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3">
        <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <label htmlFor="claims-search" className="visually-hidden">
              Buscar por siniestro, patente o vehículo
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
              placeholder="Buscar siniestro, patente o vehículo…"
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] py-2 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex items-center">
              <label htmlFor="claims-status-filter" className="visually-hidden">
                Filtrar por estado
              </label>
              <Filter
                className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400"
                aria-hidden="true"
              />
              <select
                id="claims-status-filter"
                value={statusFilter}
                onChange={(e) =>
                  setStatusFilter(e.target.value as SiniestroEstado | "")
                }
                className="rounded-lg border border-slate-700 bg-[#0b1120] py-2 pl-8 pr-3 text-xs font-medium text-slate-100 focus:border-sky-500 focus:outline-none"
              >
                <option value="">Todos los estados ({claims.length})</option>
                {visibleStatuses.map((st) => (
                  <option key={st} value={st}>
                    {isTaller && st === "PENDIENTE_AUDITORIA_HUMANA"
                      ? "En revisión técnica"
                      : CLAIM_STATUS_LABELS[st]}
                  </option>
                ))}
              </select>
            </div>

            {!isTaller && kpis.exifCount > 0 ? (
              <button
                type="button"
                aria-pressed={quickFilter === "EXIF"}
                onClick={() =>
                  setQuickFilter((prev) => (prev === "EXIF" ? "ALL" : "EXIF"))
                }
                className={`rounded-lg border px-2.5 py-2 text-xs font-medium transition-colors ${
                  quickFilter === "EXIF"
                    ? "border-amber-500/50 bg-amber-500/15 text-amber-200"
                    : "border-slate-700 bg-[#0b1120] text-slate-300 hover:border-slate-600"
                }`}
              >
                Revisión foto ({kpis.exifCount})
              </button>
            ) : null}

            {hasActiveFilters ? (
              <button
                type="button"
                onClick={() => {
                  setSearchTerm("");
                  setStatusFilter("");
                  setQuickFilter("ALL");
                }}
                className="px-2 py-1 text-xs font-medium text-sky-300 hover:text-sky-200"
              >
                Limpiar
              </button>
            ) : null}
          </div>
        </div>

        <h2 id="claims-table-heading" className="visually-hidden">
          Listado de siniestros ({filteredClaims.length})
        </h2>

        {isLoading && claims.length === 0 ? (
          <div className="space-y-2.5 py-4">
            {[1, 2, 3].map((row) => (
              <div
                key={row}
                className="h-14 animate-pulse rounded-lg border border-slate-800 bg-slate-900/70"
              />
            ))}
          </div>
        ) : filteredClaims.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-8 text-center">
            <AlertOctagon
              className="mx-auto h-7 w-7 text-slate-500"
              aria-hidden="true"
            />
            <p className="mt-2 text-sm font-medium text-slate-200">
              No hay siniestros para los filtros actuales
            </p>
            <p className="mt-1 text-xs text-slate-400">
              {canCapture
                ? "Ajustá la búsqueda o cargá un nuevo siniestro."
                : "Ajustá la búsqueda o los filtros activos."}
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
                  <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                    Siniestro y vehículo
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                    Estado
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                    Plazo Art. 56
                  </th>
                  <th scope="col" className="border-b border-slate-800 px-3 py-2.5">
                    Liquidación
                  </th>
                  <th
                    scope="col"
                    className="border-b border-slate-800 px-3 py-2.5 text-right"
                  >
                    Alertas y acción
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
                      onClick={() => onOpenConsole(claim.id)}
                      className="cursor-pointer transition-colors hover:bg-slate-900/60"
                    >
                      <th
                        scope="row"
                        className="px-3 py-3 align-middle font-normal text-slate-100"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-sm font-semibold text-sky-300">
                            {claim.numero_siniestro}
                          </span>
                          <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] text-slate-200">
                            {claim.patente}
                          </span>
                        </div>
                        <p className="mt-0.5 text-xs text-slate-300">
                          {claim.vehiculo_descripcion}
                        </p>
                        {!isTaller &&
                        (claim.taller_origen_nombre || claim.creado_por_nombre) ? (
                          <p className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                            {claim.taller_origen_nombre ? (
                              <span className="rounded border border-slate-700/80 bg-slate-900 px-1.5 py-0.5 font-medium text-slate-200">
                                {claim.taller_codigo
                                  ? `${claim.taller_codigo} · `
                                  : ""}
                                {claim.taller_origen_nombre}
                              </span>
                            ) : (
                              <span>
                                Carga: {claim.creado_por_nombre}
                              </span>
                            )}
                          </p>
                        ) : null}
                      </th>

                      <td data-label="Estado" className="px-3 py-3 align-middle">
                        <span
                          className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${getStatusBadgeClass(
                            claim.estado,
                          )}`}
                        >
                          {isTaller &&
                          claim.estado === "PENDIENTE_AUDITORIA_HUMANA"
                            ? "En revisión técnica"
                            : CLAIM_STATUS_LABELS[claim.estado]}
                        </span>
                      </td>

                      <td data-label="Plazo Art. 56" className="px-3 py-3 align-middle">
                        {isClosed ? (
                          <span className="inline-flex rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
                            Resuelto
                          </span>
                        ) : (
                          <span
                            className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold tabular-nums ${getSlaBadgeClass(
                              semaforo,
                            )}`}
                          >
                            {claim.sla_dias_restantes}d ·{" "}
                            {SLA_SEMAPHORE_LABELS[semaforo]}
                          </span>
                        )}
                      </td>

                      <td
                        data-label="Liquidación"
                        className="px-3 py-3 align-middle tabular-nums"
                      >
                        <p className="text-sm font-semibold text-emerald-300">
                          {formatArs(claim.monto_a_indemnizar_neto, {
                            decimals: 0,
                          })}
                        </p>
                        <p className="text-[11px] text-slate-400">
                          Taller{" "}
                          {formatArs(claim.total_presupuestado, {
                            decimals: 0,
                          })}{" "}
                          · CESVI{" "}
                          {formatArs(claim.total_baremo_cesvi, { decimals: 0 })}
                        </p>
                      </td>

                      <td
                        data-label="Alertas y acción"
                        className="px-3 py-3 align-middle text-right"
                      >
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          {!isTaller && claim.flag_sospecha_fraude ? (
                            <span className="rounded border border-rose-500/45 bg-rose-500/15 px-2 py-0.5 text-[11px] font-semibold text-rose-300">
                              Fraude
                            </span>
                          ) : null}
                          {claim.flag_destruccion_total ? (
                            <span className="rounded border border-orange-500/45 bg-orange-500/15 px-2 py-0.5 text-[11px] font-semibold text-orange-300">
                              DT ≥ 80%
                            </span>
                          ) : null}
                          {!isTaller && claim.flag_alerta_exif ? (
                            <span className="rounded border border-amber-500/45 bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                              Foto a revisar
                            </span>
                          ) : null}

                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenConsole(claim.id);
                            }}
                            className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25"
                          >
                            <FileSearch className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>
                              {userRole === "TALLER"
                                ? "Ver seguimiento"
                                : "Auditar"}
                            </span>
                          </button>

                          {canCapture ? (
                            <button
                              type="button"
                              aria-label={`Capturar fotos para ${claim.numero_siniestro}`}
                              title="Cargar fotos"
                              onClick={(e) => {
                                e.stopPropagation();
                                onOpenCapture(claim.id);
                              }}
                              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 transition-colors hover:bg-slate-700"
                            >
                              <Camera className="h-3.5 w-3.5" aria-hidden="true" />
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
