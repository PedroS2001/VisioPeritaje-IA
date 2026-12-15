import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  Clock,
  Cpu,
  Flame,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";

import {
  analyzeClaimDamage,
  ApiClientError,
  getClaimDetail,
  listClaims,
} from "../api/client";
import { AuditTimelinePanel } from "../components/AuditTimelinePanel";
import { CesviAuditPanel } from "../components/CesviAuditPanel";
import { DamageCanvas } from "../components/DamageCanvas";
import { ErrorAlert } from "../components/ErrorAlert";
import { OnboardingCompare } from "../components/OnboardingCompare";
import {
  CLAIM_STATUS_LABELS,
  computeSlaSemaphoreFromDays,
  type ClaimDetailResponse,
  type ClaimSummaryResponse,
  type PieceCode,
  type SettlementResponse,
  type UserRole,
} from "../types/domain";

interface AdjusterConsolePageProps {
  userRole: UserRole;
  initialClaimId: string | null;
  onSelectClaimId: (claimId: string) => void;
  onBackToInbox: () => void;
}

type LeftConsoleTab = "evidence" | "policy" | "audit";

export function AdjusterConsolePage({
  userRole,
  initialClaimId,
  onSelectClaimId,
  onBackToInbox,
}: AdjusterConsolePageProps) {
  const [claimsList, setClaimsList] = useState<ClaimSummaryResponse[]>([]);
  const [activeClaimId, setActiveClaimId] = useState<string>(
    initialClaimId ?? "",
  );
  const [claimDetail, setClaimDetail] = useState<ClaimDetailResponse | null>(
    null,
  );
  const [liveSettlement, setLiveSettlement] =
    useState<SettlementResponse | null>(null);
  const [selectedPieceCode, setSelectedPieceCode] =
    useState<PieceCode | null>(null);
  const [leftTab, setLeftTab] = useState<LeftConsoleTab>("evidence");
  const [clearFraudRequestNonce, setClearFraudRequestNonce] = useState(0);
  const [rejectFraudRequestNonce, setRejectFraudRequestNonce] = useState(0);
  const [auditRefreshKey, setAuditRefreshKey] = useState(0);

  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isAnalyzing, setIsAnalyzing] = useState<boolean>(false);
  const [error, setError] = useState<ApiClientError | null>(null);
  const loadControllerRef = useRef<AbortController | null>(null);
  const analyzeControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (initialClaimId) {
      setActiveClaimId(initialClaimId);
    }
  }, [initialClaimId]);

  useEffect(() => {
    const controller = new AbortController();
    listClaims({ signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        setClaimsList(res.data.items);
        if (!activeClaimId && res.data.items.length > 0) {
          const preferred =
            res.data.items.find((c) => c.numero_siniestro === "#2026-088412") ??
            res.data.items[0];
          setActiveClaimId(preferred.id);
          onSelectClaimId(preferred.id);
        }
      })
      .catch(() => {
        // El detalle principal reportará el error si falla
      });

    return () => {
      controller.abort();
    };
  }, [activeClaimId, onSelectClaimId]);

  const loadDetail = useCallback(async (claimId: string) => {
    if (!claimId) {
      setIsLoading(false);
      return;
    }
    loadControllerRef.current?.abort();
    const controller = new AbortController();
    loadControllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const res = await getClaimDetail(claimId, controller.signal);
      if (loadControllerRef.current === controller) {
        setClaimDetail(res.data);
        setLiveSettlement(null);
        setSelectedPieceCode(null);
      }
    } catch (err) {
      if (loadControllerRef.current === controller) {
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError("No se pudo cargar el expediente del siniestro."),
        );
      }
    } finally {
      if (loadControllerRef.current === controller) {
        setIsLoading(false);
        loadControllerRef.current = null;
      }
    }
  }, []);

  useEffect(() => {
    analyzeControllerRef.current?.abort();
    analyzeControllerRef.current = null;
    setIsAnalyzing(false);
    setLeftTab("evidence");

    if (activeClaimId) {
      void loadDetail(activeClaimId);
    }
    return () => {
      loadControllerRef.current?.abort();
      analyzeControllerRef.current?.abort();
    };
  }, [activeClaimId, loadDetail]);

  const handleRunAnalyze = async () => {
    if (!claimDetail) {
      return;
    }
    analyzeControllerRef.current?.abort();
    const controller = new AbortController();
    analyzeControllerRef.current = controller;

    setIsAnalyzing(true);
    setError(null);

    try {
      await analyzeClaimDamage(
        claimDetail.id,
        { include_budget_context: true, prefer_failover: true },
        controller.signal,
      );
      if (analyzeControllerRef.current !== controller) {
        return;
      }
      await loadDetail(claimDetail.id);
    } catch (err) {
      if (analyzeControllerRef.current === controller) {
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError("No se pudo ejecutar el análisis automático."),
        );
      }
    } finally {
      if (analyzeControllerRef.current === controller) {
        setIsAnalyzing(false);
        analyzeControllerRef.current = null;
      }
    }
  };

  const handleSettlementUpdated = useCallback(
    (updated: SettlementResponse) => {
      setLiveSettlement(updated);
      setAuditRefreshKey((prev) => prev + 1);
      if (claimDetail) {
        void getClaimDetail(claimDetail.id)
          .then((res) => setClaimDetail(res.data))
          .catch(() => {});
      }
    },
    [claimDetail],
  );

  const latestAssessment = claimDetail?.dictamenes_ia[0] ?? null;
  const slaSemaphore = claimDetail
    ? computeSlaSemaphoreFromDays(claimDetail.sla_dias_restantes)
    : "VERDE";

  const isTaller = userRole === "TALLER";
  const canAnalyzeRole =
    userRole === "PERITO_AUDITOR" || userRole === "GERENTE_ANTIFRAUDE";

  const canRunAnalyze =
    canAnalyzeRole &&
    Boolean(claimDetail) &&
    claimDetail?.fotos.length !== 0 &&
    claimDetail?.estado !== "LIQUIDADO_OFICIAL" &&
    claimDetail?.estado !== "RECHAZADO" &&
    claimDetail?.estado !== "BLOQUEADO_ANTIFRAUDE" &&
    claimDetail?.estado !== "DESTRUCCION_TOTAL";

  const effectiveTotalLoss = Boolean(
    (liveSettlement ?? claimDetail?.liquidacion_oficial)?.es_destruccion_total,
  );
  const hasPreexisting = Boolean(
    latestAssessment?.detecciones.some((d) => d.presente_en_inspeccion_previa) ||
      claimDetail?.fotos_inspeccion_previa.some(
        (p) => p.danos_preexistentes_json.length > 0,
      ),
  );
  const hasPolicyAlert = Boolean(
    (!isTaller && claimDetail?.flag_sospecha_fraude) ||
      (!isTaller && claimDetail?.flag_alerta_exif) ||
      claimDetail?.flag_requiere_fosa_mecanica ||
      hasPreexisting,
  );

  return (
    <div className="space-y-4">
      {/* Barra contextual única (~52px) */}
      <section className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onBackToInbox}
            aria-label="Volver a Siniestros"
            title="Volver a Siniestros"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          </button>

          <label htmlFor="console-claim-selector" className="visually-hidden">
            Seleccionar expediente
          </label>
          <select
            id="console-claim-selector"
            value={activeClaimId}
            onChange={(e) => {
              const id = e.target.value;
              setActiveClaimId(id);
              onSelectClaimId(id);
            }}
            className="max-w-full rounded-lg border border-slate-700 bg-[#0b1120] px-2.5 py-1.5 text-xs font-medium text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            {claimsList.map((item) => (
              <option key={item.id} value={item.id}>
                {item.numero_siniestro} · {item.patente}
                {!isTaller && (item.taller_codigo || item.taller_origen_nombre)
                  ? ` · ${item.taller_codigo ?? item.taller_origen_nombre}`
                  : ""}{" "}
                ·{" "}
                {isTaller && item.estado === "PENDIENTE_AUDITORIA_HUMANA"
                  ? "En revisión técnica"
                  : CLAIM_STATUS_LABELS[item.estado]}
              </option>
            ))}
          </select>

          {claimDetail ? (
            <span className="hidden truncate text-xs text-slate-300 md:inline">
              {userRole === "TALLER" ? (
                <strong className="mr-1.5 rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                  Seguimiento Taller
                </strong>
              ) : null}
              {claimDetail.vehiculo.marca} {claimDetail.vehiculo.modelo}{" "}
              {claimDetail.vehiculo.anio} · Póliza{" "}
              <strong className="font-mono text-slate-200">
                {claimDetail.poliza.numero_poliza}
              </strong>
              {!isTaller && claimDetail.taller_origen_nombre ? (
                <span className="ml-2 rounded border border-slate-700 bg-slate-800/80 px-1.5 py-0.5 text-[11px] font-medium text-slate-200">
                  {claimDetail.taller_codigo
                    ? `${claimDetail.taller_codigo} · `
                    : ""}
                  {claimDetail.taller_origen_nombre}
                </span>
              ) : null}
            </span>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {claimDetail ? (
            <span
              className={`inline-flex h-8 items-center gap-1.5 rounded-full border px-2.5 text-xs font-semibold tabular-nums ${
                slaSemaphore === "VERDE"
                  ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                  : slaSemaphore === "AMARILLO"
                    ? "border-amber-500/45 bg-amber-500/15 text-amber-300"
                    : "border-rose-500/45 bg-rose-500/15 text-rose-300"
              }`}
            >
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{claimDetail.sla_dias_restantes}d restantes</span>
            </span>
          ) : null}

          {canAnalyzeRole ? (
            <button
              type="button"
              disabled={!canRunAnalyze || isAnalyzing || isLoading}
              onClick={() => void handleRunAnalyze()}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAnalyzing ? "Analizando…" : "Analizar IA"}</span>
            </button>
          ) : null}

          <button
            type="button"
            disabled={isLoading || isAnalyzing}
            onClick={() => void loadDetail(activeClaimId)}
            aria-label="Recargar expediente"
            title="Recargar"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
          </button>

          {isLoading || isAnalyzing ? (
            <button
              type="button"
              onClick={() => {
                loadControllerRef.current?.abort();
                analyzeControllerRef.current?.abort();
              }}
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 text-xs font-medium text-rose-200"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cancelar</span>
            </button>
          ) : null}
        </div>
      </section>

      {userRole === "TALLER" ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border border-amber-500/40 bg-amber-950/30 px-3.5 py-2.5 text-xs text-amber-100"
        >
          <ShieldAlert
            className="h-4 w-4 shrink-0 text-amber-400"
            aria-hidden="true"
          />
          <span>
            Vista de consulta para <strong>Taller Homologado</strong>. Los
            ajustes y aprobación corresponden al Perito Auditor.
          </span>
        </div>
      ) : null}

      {/* Banner prioritario condicional (solo fraude para roles internos o destrucción total) */}
      {claimDetail &&
      ((!isTaller && claimDetail.flag_sospecha_fraude) || effectiveTotalLoss) ? (
        <div
          role="alert"
          className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
            !isTaller && claimDetail.flag_sospecha_fraude
              ? "border-rose-500/50 bg-rose-950/35 text-rose-100"
              : "border-orange-500/50 bg-orange-950/30 text-orange-100"
          }`}
        >
          <span className="flex items-center gap-2 font-semibold">
            {!isTaller && claimDetail.flag_sospecha_fraude ? (
              <>
                <ShieldAlert className="h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
                <span>
                  Alerta antifraude: se detectaron fotografías coincidentes con otro
                  siniestro.
                </span>
              </>
            ) : (
              <>
                <Flame className="h-4 w-4 shrink-0 text-orange-400" aria-hidden="true" />
                <span>
                  Destrucción Total (≥ 80% de la suma asegurada).
                </span>
              </>
            )}
          </span>

          {!isTaller && claimDetail.flag_sospecha_fraude && leftTab !== "policy" ? (
            <button
              type="button"
              onClick={() => setLeftTab("policy")}
              className="font-semibold text-rose-200 underline underline-offset-2 hover:text-white"
            >
              Revisar en Póliza y Fraude
            </button>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadDetail(activeClaimId)}
          onDismiss={() => setError(null)}
        />
      ) : null}

      {claimDetail ? (
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          {/* Columna izquierda: Tabs [Evidencia | Póliza y Fraude] */}
          <div className="space-y-3 xl:col-span-5">
            <div
              role="tablist"
              aria-label="Vistas del expediente"
              className="ui-tablist rounded-t-xl border border-b-0 border-slate-800 bg-[#111827] px-2 pt-1"
            >
              <button
                id="tab-evidence"
                type="button"
                role="tab"
                aria-selected={leftTab === "evidence"}
                onClick={() => setLeftTab("evidence")}
                className="ui-tab"
              >
                Evidencia
              </button>
              <button
                id="tab-policy"
                type="button"
                role="tab"
                aria-selected={leftTab === "policy"}
                onClick={() => setLeftTab("policy")}
                className="ui-tab inline-flex items-center gap-1.5"
              >
                <span>{isTaller ? "Póliza y Alta" : "Póliza y Fraude"}</span>
                {hasPolicyAlert ? (
                  <span
                    aria-label="Con alertas"
                    className={`h-2 w-2 rounded-full ${
                      !isTaller && claimDetail.flag_sospecha_fraude
                        ? "bg-rose-400"
                        : "bg-amber-400"
                    }`}
                  />
                ) : null}
              </button>
              {userRole !== "TALLER" ? (
                <button
                  id="tab-audit"
                  type="button"
                  role="tab"
                  aria-selected={leftTab === "audit"}
                  onClick={() => setLeftTab("audit")}
                  className="ui-tab"
                >
                  Auditoría
                </button>
              ) : null}
            </div>

            <div
              role="tabpanel"
              aria-labelledby="tab-evidence"
              hidden={leftTab !== "evidence"}
            >
              {leftTab === "evidence" ? (
                <DamageCanvas
                  claimId={claimDetail.id}
                  claimDateIso={claimDetail.fecha_denuncia}
                  photos={claimDetail.fotos}
                  latestAssessment={latestAssessment}
                  selectedPieceCode={selectedPieceCode}
                  onSelectPiece={setSelectedPieceCode}
                />
              ) : null}
            </div>

            <div
              role="tabpanel"
              aria-labelledby="tab-policy"
              hidden={leftTab !== "policy"}
            >
              {leftTab === "policy" ? (
                <OnboardingCompare
                  onboardingPhotos={claimDetail.fotos_inspeccion_previa}
                  claimReportDateIso={claimDetail.fecha_denuncia}
                  latestAssessment={latestAssessment}
                  flagSospechaFraude={claimDetail.flag_sospecha_fraude}
                  fraudeDesestimado={claimDetail.fraude_desestimado}
                  flagAlertaExif={claimDetail.flag_alerta_exif}
                  flagRequiereFosaMecanica={
                    claimDetail.flag_requiere_fosa_mecanica
                  }
                  twinClaimId={claimDetail.twin_claim_id}
                  hideInternalFraud={isTaller}
                  canClearFraud={
                    userRole === "GERENTE_ANTIFRAUDE" &&
                    (claimDetail.flag_sospecha_fraude ||
                      Boolean(liveSettlement?.bloqueada_por_fraude)) &&
                    claimDetail.estado !== "LIQUIDADO_OFICIAL" &&
                    claimDetail.estado !== "RECHAZADO"
                  }
                  canRejectFraud={
                    userRole === "GERENTE_ANTIFRAUDE" &&
                    (claimDetail.flag_sospecha_fraude ||
                      Boolean(liveSettlement?.bloqueada_por_fraude)) &&
                    claimDetail.estado !== "LIQUIDADO_OFICIAL" &&
                    claimDetail.estado !== "RECHAZADO"
                  }
                  onRequestClearFraud={() =>
                    setClearFraudRequestNonce((prev) => prev + 1)
                  }
                  onRequestRejectFraud={() =>
                    setRejectFraudRequestNonce((prev) => prev + 1)
                  }
                  onOpenTwinClaim={(twinId) => {
                    setActiveClaimId(twinId);
                    onSelectClaimId(twinId);
                  }}
                />
              ) : null}
            </div>

            {userRole !== "TALLER" ? (
              <div
                role="tabpanel"
                aria-labelledby="tab-audit"
                hidden={leftTab !== "audit"}
              >
                {leftTab === "audit" ? (
                  <AuditTimelinePanel
                    claimId={claimDetail.id}
                    refreshKey={auditRefreshKey}
                  />
                ) : null}
              </div>
            ) : null}
          </div>

          <div className="xl:col-span-7">
            <CesviAuditPanel
              claim={claimDetail}
              userRole={userRole}
              liveSettlement={liveSettlement}
              selectedPieceCode={selectedPieceCode}
              clearFraudRequestNonce={clearFraudRequestNonce}
              rejectFraudRequestNonce={rejectFraudRequestNonce}
              onSelectPiece={setSelectedPieceCode}
              onSettlementUpdated={handleSettlementUpdated}
              onBudgetSupplementCreated={() => {
                setAuditRefreshKey((prev) => prev + 1);
                void loadDetail(claimDetail.id);
              }}
            />
          </div>
        </div>
      ) : isLoading ? (
        <div className="h-64 animate-pulse rounded-xl border border-slate-800 bg-slate-900/70" />
      ) : null}
    </div>
  );
}
