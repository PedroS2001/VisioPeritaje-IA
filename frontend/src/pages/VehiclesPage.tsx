import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Camera,
  Car,
  CheckCircle2,
  ClipboardCheck,
  Filter,
  Lock,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Wrench,
  X,
} from "lucide-react";

import { ApiClientError, listVehicles } from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import { VehicleCreateModal } from "../components/VehicleCreateModal";
import { VehicleOnboardingPhotosModal } from "../components/VehicleOnboardingPhotosModal";
import {
  formatArs,
  formatDateAr,
  FRANQUICIA_TYPE_LABELS,
  POLICY_STATUS_LABELS,
  type OnboardingPhotoResponse,
  type PolizaEstado,
  type UserRole,
  type VehicleSummaryResponse,
} from "../types/domain";

interface VehiclesPageProps {
  userRole: UserRole;
  onStartClaimForVehicle: (patente: string) => void;
}

type VehicleQuickFilter = "ALL" | "VIGENTE" | "OEM_READY" | "WITH_CLAIMS";

const ALL_POLICY_STATUSES: PolizaEstado[] = [
  "VIGENTE",
  "SUSPENDIDA",
  "ANULADA",
  "VENCIDA",
];

function getPolicyBadgeClass(estado: PolizaEstado): string {
  switch (estado) {
    case "VIGENTE":
      return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    case "SUSPENDIDA":
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    case "ANULADA":
    case "VENCIDA":
      return "border-rose-500/45 bg-rose-500/15 text-rose-300";
  }
}

export function VehiclesPage({
  userRole,
  onStartClaimForVehicle,
}: VehiclesPageProps) {
  const [vehicles, setVehicles] = useState<VehicleSummaryResponse[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [policyFilter, setPolicyFilter] = useState<PolizaEstado | "">("");
  const [quickFilter, setQuickFilter] = useState<VehicleQuickFilter>("ALL");
  const [createOpen, setCreateOpen] = useState(false);
  const [photosModalVehicleId, setPhotosModalVehicleId] = useState<
    string | null
  >(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const controllerRef = useRef<AbortController | null>(null);

  const loadVehicles = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const response = await listVehicles({ signal: controller.signal });
      if (controllerRef.current === controller) {
        setVehicles(response.data.items);
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          if (!err.isAborted) {
            setError(err);
          }
        } else {
          setError(
            new ApiClientError(
              "No fue posible recuperar el padrón de vehículos asegurados.",
              { code: "VEHICLES_FETCH_ERROR" },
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
    void loadVehicles();
    return () => {
      controllerRef.current?.abort();
    };
  }, [loadVehicles]);

  const handleVehicleCreated = useCallback((created: VehicleSummaryResponse) => {
    setVehicles((prev) => [
      created,
      ...prev.filter((item) => item.id !== created.id),
    ]);
    setStatusMessage(
      `Vehículo ${created.patente} registrado con póliza ${created.poliza.numero_poliza}, ${created.oem_parts_count} referencias OEM y ${created.onboarding_photos_count} foto(s) previa(s).`,
    );
  }, []);

  const handleOnboardingPhotosUpdated = useCallback(
    (vehicleId: string, addedPhotos: OnboardingPhotoResponse[]) => {
      setVehicles((prev) =>
        prev.map((item) => {
          if (item.id !== vehicleId) {
            return item;
          }
          const existingIds = new Set(
            item.fotos_inspeccion_previa.map((p) => p.id),
          );
          const merged = [
            ...item.fotos_inspeccion_previa,
            ...addedPhotos.filter((p) => !existingIds.has(p.id)),
          ];
          return {
            ...item,
            onboarding_photos_count: merged.length,
            fotos_inspeccion_previa: merged,
          };
        }),
      );
      setStatusMessage(
        `Se agregaron ${addedPhotos.length} fotografía(s) de inspección previa al legajo.`,
      );
    },
    [],
  );

  const activePhotosModalVehicle = useMemo(
    () => vehicles.find((v) => v.id === photosModalVehicleId) ?? null,
    [vehicles, photosModalVehicleId],
  );

  const kpis = useMemo(() => {
    const vigentes = vehicles.filter(
      (v) => v.poliza.estado === "VIGENTE",
    ).length;
    const oemReady = vehicles.filter((v) => v.oem_catalog_ready).length;
    const withClaims = vehicles.filter((v) => v.siniestros_count > 0).length;
    return {
      total: vehicles.length,
      vigentes,
      oemReady,
      withClaims,
    };
  }, [vehicles]);

  const filteredVehicles = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return vehicles.filter((vehicle) => {
      if (policyFilter && vehicle.poliza.estado !== policyFilter) {
        return false;
      }
      if (quickFilter === "VIGENTE" && vehicle.poliza.estado !== "VIGENTE") {
        return false;
      }
      if (quickFilter === "OEM_READY" && !vehicle.oem_catalog_ready) {
        return false;
      }
      if (quickFilter === "WITH_CLAIMS" && vehicle.siniestros_count === 0) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        vehicle.patente.toLowerCase().includes(q) ||
        vehicle.vin.toLowerCase().includes(q) ||
        vehicle.vehiculo_descripcion.toLowerCase().includes(q) ||
        vehicle.poliza.numero_poliza.toLowerCase().includes(q) ||
        vehicle.poliza.asegurado_nombre.toLowerCase().includes(q)
      );
    });
  }, [vehicles, searchTerm, policyFilter, quickFilter]);

  const canCreate =
    userRole === "PERITO_AUDITOR" || userRole === "GERENTE_ANTIFRAUDE";
  const canStartClaim =
    userRole === "PERITO_AUDITOR" ||
    userRole === "GERENTE_ANTIFRAUDE" ||
    userRole === "TALLER";

  const hasActiveFilters = Boolean(
    searchTerm || policyFilter || quickFilter !== "ALL",
  );

  const statTabs = [
    {
      id: "ALL" as const,
      label: "Total vehículos",
      count: kpis.total,
      valueClass: "text-white",
      icon: <Car className="h-4 w-4 text-sky-400" aria-hidden="true" />,
    },
    {
      id: "VIGENTE" as const,
      label: "Pólizas vigentes",
      count: kpis.vigentes,
      valueClass: "text-emerald-300",
      icon: (
        <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
      ),
    },
    {
      id: "OEM_READY" as const,
      label: "Catálogo OEM listo",
      count: kpis.oemReady,
      valueClass: "text-sky-300",
      icon: <Wrench className="h-4 w-4 text-sky-400" aria-hidden="true" />,
    },
    {
      id: "WITH_CLAIMS" as const,
      label: "Con siniestros",
      count: kpis.withClaims,
      valueClass: "text-amber-300",
      icon: (
        <ClipboardCheck
          className="h-4 w-4 text-amber-400"
          aria-hidden="true"
        />
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white">
            Vehículos asegurados
          </h1>
          <p className="text-xs text-slate-400">
            Padrón multi-tenant de unidades, pólizas vigentes y cobertura de
            repuestos OEM por VIN.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadVehicles()}
            disabled={isLoading}
            aria-label="Actualizar vehículos"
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

          {canCreate ? (
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-sky-500 px-3.5 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>+ Nuevo vehículo</span>
            </button>
          ) : (
            <span className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/90 px-3 text-xs font-medium text-slate-400">
              <Lock className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
              <span>
                {userRole === "TALLER"
                  ? "Solo lectura · Taller (alta exclusiva de Perito)"
                  : "Solo lectura · Gerencia Antifraude"}
              </span>
            </span>
          )}
        </div>
      </div>

      {statusMessage ? (
        <div
          role="status"
          className="flex items-center justify-between gap-3 rounded-xl border border-emerald-500/40 bg-emerald-950/35 px-4 py-3 text-xs text-emerald-100"
        >
          <span className="flex items-center gap-2">
            <CheckCircle2
              className="h-4 w-4 shrink-0 text-emerald-400"
              aria-hidden="true"
            />
            <span>{statusMessage}</span>
          </span>
          <button
            type="button"
            onClick={() => setStatusMessage(null)}
            aria-label="Ocultar aviso"
            className="text-emerald-300 hover:text-white"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      <section
        aria-label="Indicadores del padrón"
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
              <div className="shrink-0">{tab.icon}</div>
            </button>
          );
        })}
      </section>

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadVehicles()}
          onDismiss={() => setError(null)}
        />
      ) : null}

      <section className="space-y-3 rounded-xl border border-slate-800 bg-[#111827] p-4">
        <search>
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
            <div className="relative flex-1">
              <label htmlFor="vehicles-search" className="visually-hidden">
                Buscar por patente, VIN, modelo, póliza o titular
              </label>
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="vehicles-search"
                type="search"
                enterKeyHint="search"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Buscar patente, VIN, modelo, póliza o asegurado…"
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] py-2 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex items-center">
                <label
                  htmlFor="vehicles-policy-filter"
                  className="visually-hidden"
                >
                  Filtrar por estado de póliza
                </label>
                <Filter
                  className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400"
                  aria-hidden="true"
                />
                <select
                  id="vehicles-policy-filter"
                  value={policyFilter}
                  onChange={(e) =>
                    setPolicyFilter(e.target.value as PolizaEstado | "")
                  }
                  className="rounded-lg border border-slate-700 bg-[#0b1120] py-2 pl-8 pr-3 text-xs font-medium text-slate-100 focus:border-sky-500 focus:outline-none"
                >
                  <option value="">
                    Todas las pólizas ({vehicles.length})
                  </option>
                  {ALL_POLICY_STATUSES.map((st) => (
                    <option key={st} value={st}>
                      {POLICY_STATUS_LABELS[st]}
                    </option>
                  ))}
                </select>
              </div>

              {hasActiveFilters ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchTerm("");
                    setPolicyFilter("");
                    setQuickFilter("ALL");
                  }}
                  className="px-2 py-1 text-xs font-medium text-sky-300 hover:text-sky-200"
                >
                  Limpiar
                </button>
              ) : null}
            </div>
          </div>
        </search>

        <h2 id="vehicles-table-heading" className="visually-hidden">
          Listado de vehículos asegurados ({filteredVehicles.length})
        </h2>

        {isLoading && vehicles.length === 0 ? (
          <div className="space-y-2.5 py-4">
            {[1, 2, 3].map((row) => (
              <div
                key={row}
                className="h-14 animate-pulse rounded-lg border border-slate-800 bg-slate-900/70"
              />
            ))}
          </div>
        ) : filteredVehicles.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-8 text-center">
            <Car
              className="mx-auto h-7 w-7 text-slate-500"
              aria-hidden="true"
            />
            <p className="mt-2 text-sm font-medium text-slate-200">
              No hay vehículos para los filtros actuales
            </p>
            <p className="mt-1 text-xs text-slate-400">
              Ajustá la búsqueda o registrá una nueva unidad asegurada.
            </p>
          </div>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-labelledby="vehicles-table-heading"
            className="table-wrapper responsive-table"
          >
            <table className="text-left text-sm">
              <thead className="bg-[#0b1120] text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <tr>
                  <th
                    scope="col"
                    className="border-b border-slate-800 px-3 py-2.5"
                  >
                    Vehículo y VIN
                  </th>
                  <th
                    scope="col"
                    className="border-b border-slate-800 px-3 py-2.5"
                  >
                    Póliza y titular
                  </th>
                  <th
                    scope="col"
                    className="border-b border-slate-800 px-3 py-2.5"
                  >
                    Suma asegurada / Franquicia
                  </th>
                  <th
                    scope="col"
                    className="border-b border-slate-800 px-3 py-2.5"
                  >
                    Catálogo OEM y siniestros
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
                {filteredVehicles.map((vehicle) => {
                  const isPercent =
                    vehicle.poliza.tipo_franquicia === "PORCENTUAL_SUMA" ||
                    vehicle.poliza.tipo_franquicia === "PORCENTUAL_DANO";
                  return (
                    <tr
                      key={vehicle.id}
                      data-testid={`vehicle-row-${vehicle.patente}`}
                      className="transition-colors hover:bg-slate-900/60"
                    >
                      <th
                        scope="row"
                        className="px-3 py-3 align-middle font-normal text-slate-100"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded border border-sky-500/35 bg-sky-500/10 px-2 py-0.5 font-mono text-xs font-semibold text-sky-200">
                            {vehicle.patente}
                          </span>
                          {vehicle.color ? (
                            <span className="text-[11px] text-slate-400">
                              {vehicle.color}
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs font-medium text-slate-100">
                          {vehicle.vehiculo_descripcion}
                        </p>
                        <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                          VIN {vehicle.vin}
                        </p>
                      </th>

                      <td
                        data-label="Póliza y titular"
                        className="px-3 py-3 align-middle"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs font-semibold text-slate-200">
                            {vehicle.poliza.numero_poliza}
                          </span>
                          <span
                            className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${getPolicyBadgeClass(
                              vehicle.poliza.estado,
                            )}`}
                          >
                            {POLICY_STATUS_LABELS[vehicle.poliza.estado]}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-slate-200">
                          {vehicle.poliza.asegurado_nombre}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          Vigencia hasta{" "}
                          {formatDateAr(vehicle.poliza.vigencia_hasta)}
                        </p>
                      </td>

                      <td
                        data-label="Suma / Franquicia"
                        className="px-3 py-3 align-middle tabular-nums"
                      >
                        <p className="text-sm font-semibold text-emerald-300">
                          {formatArs(vehicle.poliza.suma_asegurada, {
                            decimals: 0,
                          })}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          Franq. {FRANQUICIA_TYPE_LABELS[vehicle.poliza.tipo_franquicia]}:{" "}
                          {isPercent
                            ? `${vehicle.poliza.valor_franquicia}%`
                            : formatArs(vehicle.poliza.valor_franquicia, {
                                decimals: 0,
                              })}
                        </p>
                      </td>

                      <td
                        data-label="OEM y siniestros"
                        className="px-3 py-3 align-middle"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                              vehicle.oem_catalog_ready
                                ? "border-sky-500/40 bg-sky-500/15 text-sky-200"
                                : "border-amber-500/40 bg-amber-500/15 text-amber-200"
                            }`}
                          >
                            OEM {vehicle.oem_parts_count}/12
                          </span>
                          <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-slate-300 tabular-nums">
                            {vehicle.siniestros_count}{" "}
                            {vehicle.siniestros_count === 1
                              ? "siniestro"
                              : "siniestros"}
                          </span>
                          <span
                            className={`rounded border px-2 py-0.5 text-[11px] tabular-nums ${
                              vehicle.onboarding_photos_count > 0
                                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                                : "border-amber-500/40 bg-amber-500/15 text-amber-200"
                            }`}
                          >
                            Alta: {vehicle.onboarding_photos_count}{" "}
                            {vehicle.onboarding_photos_count === 1
                              ? "foto"
                              : "fotos"}
                          </span>
                        </div>
                      </td>

                      <td
                        data-label="Acción"
                        className="px-3 py-3 align-middle text-right"
                      >
                        <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => setPhotosModalVehicleId(vehicle.id)}
                            className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 transition-colors hover:bg-slate-700"
                          >
                            <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{canCreate ? "Fotos alta" : "Ver fotos alta"}</span>
                          </button>
                          {canStartClaim &&
                          vehicle.poliza.estado === "VIGENTE" ? (
                            <button
                              type="button"
                              onClick={() =>
                                onStartClaimForVehicle(vehicle.patente)
                              }
                              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25"
                            >
                              <Camera
                                className="h-3.5 w-3.5"
                                aria-hidden="true"
                              />
                              <span>Nuevo siniestro</span>
                            </button>
                          ) : (
                            <span className="text-xs text-slate-500">
                              {vehicle.poliza.estado !== "VIGENTE"
                                ? "Póliza no vigente"
                                : ""}
                            </span>
                          )}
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

      <VehicleCreateModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={handleVehicleCreated}
      />

      <VehicleOnboardingPhotosModal
        vehicle={activePhotosModalVehicle}
        userRole={userRole}
        onClose={() => setPhotosModalVehicleId(null)}
        onPhotosUpdated={handleOnboardingPhotosUpdated}
      />
    </div>
  );
}
