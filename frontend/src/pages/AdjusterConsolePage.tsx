import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  Clock,
  Cpu,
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
import { CesviAuditPanel } from "../components/CesviAuditPanel";
import { DamageCanvas } from "../components/DamageCanvas";
import { ErrorAlert } from "../components/ErrorAlert";
import { OnboardingCompare } from "../components/OnboardingCompare";
import {
  CLAIM_STATUS_LABELS,
  computeSlaSemaphoreFromDays,
  SLA_SEMAPHORE_LABELS,
  type ClaimDetailResponse,
  type ClaimSummaryResponse,
  type PieceCode,
  type SettlementResponse,
  type UserRole,
  type VisionDamageAssessmentResponse,
} from "../types/domain";

interface AdjusterConsolePageProps {
  userRole: UserRole;
  initialClaimId: string | null;
  onSelectClaimId: (claimId: string) => void;
  onBackToInbox: () => void;
}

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
  const [latestVlmTelemetry, setLatestVlmTelemetry] =
    useState<VisionDamageAssessmentResponse | null>(null);
  const [selectedPieceCode, setSelectedPieceCode] =
    useState<PieceCode | null>(null);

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
    setLatestVlmTelemetry(null);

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
      const vlmRes = await analyzeClaimDamage(
        claimDetail.id,
        { include_budget_context: true, prefer_failover: true },
        controller.signal,
      );
      if (analyzeControllerRef.current !== controller) {
        return;
      }
      setLatestVlmTelemetry(vlmRes.data);
      await loadDetail(claimDetail.id);
    } catch (err) {
      if (analyzeControllerRef.current === controller) {
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError("No se pudo ejecutar el análisis VLM."),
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

  const canRunAnalyze =
    Boolean(claimDetail) &&
    claimDetail?.fotos.length !== 0 &&
    claimDetail?.estado !== "LIQUIDADO_OFICIAL" &&
    claimDetail?.estado !== "RECHAZADO" &&
    claimDetail?.estado !== "BLOQUEADO_ANTIFRAUDE" &&
    claimDetail?.estado !== "DESTRUCCION_TOTAL";

  return (
    <div className="space-y-5">
      {/* Barra de selección y controles rápidos */}
      <section className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-[#111827] p-4 lg:flex-row lg:items-center">
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={onBackToInbox}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Bandeja</span>
          </button>

          <label htmlFor="console-claim-selector" className="visually-hidden">
            Seleccionar expediente en consola
          </label>
          <select
            id="console-claim-selector"
            value={activeClaimId}
            onChange={(e) => {
              const id = e.target.value;
              setActiveClaimId(id);
              onSelectClaimId(id);
            }}
            className="rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs font-medium text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            {claimsList.map((item) => (
              <option key={item.id} value={item.id}>
                {item.numero_siniestro} · {item.patente} ·{" "}
                {CLAIM_STATUS_LABELS[item.estado]}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!canRunAnalyze || isAnalyzing || isLoading}
            onClick={() => void handleRunAnalyze()}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {isAnalyzing ? "Analizando VLM…" : "Ejecutar Análisis VLM"}
            </span>
          </button>

          <button
            type="button"
            disabled={isLoading || isAnalyzing}
            onClick={() => void loadDetail(activeClaimId)}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Recargar</span>
          </button>

          {isLoading || isAnalyzing ? (
            <button
              type="button"
              onClick={() => {
                loadControllerRef.current?.abort();
                analyzeControllerRef.current?.abort();
              }}
              className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200"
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
          className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-100"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
          <span>
            Vista de consulta para <strong>Taller Homologado</strong>. El cálculo CESVI, ajuste
            manual y sign-off ERP están reservados a <strong>PERITO_AUDITOR</strong> y{" "}
            <strong>GERENTE_ANTIFRAUDE</strong>.
          </span>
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
        <>
          {/* Franja superior de contexto estilo Wireframe 2 */}
          <section className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-[#111827] px-5 py-3.5 lg:flex-row lg:items-center">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs sm:text-sm">
              <span>
                <span className="text-slate-400">Siniestro: </span>
                <strong className="font-mono text-white">
                  {claimDetail.numero_siniestro}
                </strong>
              </span>
              <span>
                <span className="text-slate-400">Póliza: </span>
                <strong className="font-mono text-slate-100">
                  {claimDetail.poliza.numero_poliza}
                </strong>
              </span>
              <span>
                <span className="text-slate-400">Vehículo: </span>
                <strong className="text-slate-100">
                  {claimDetail.vehiculo.marca} {claimDetail.vehiculo.modelo}{" "}
                  {claimDetail.vehiculo.version ?? ""} {claimDetail.vehiculo.anio}
                </strong>
              </span>
              <span>
                <span className="text-slate-400">Dominio: </span>
                <strong className="font-mono text-sky-300">
                  {claimDetail.vehiculo.patente}
                </strong>
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {latestVlmTelemetry ? (
                <span className="rounded-md border border-sky-500/35 bg-sky-500/10 px-2.5 py-1 font-mono text-[11px] text-sky-200">
                  {latestVlmTelemetry.ai_execution_telemetry.vlm_backend} ·{" "}
                  {latestVlmTelemetry.ai_execution_telemetry.latency_ms} ms ·{" "}
                  {latestVlmTelemetry.ai_execution_telemetry.tokens_usage.total_tokens} tok
                </span>
              ) : latestAssessment ? (
                <span className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-[11px] text-slate-300">
                  VLM: {latestAssessment.vlm_model_name} · {latestAssessment.latency_ms} ms · USD{" "}
                  {latestAssessment.telemetry_estimated_cost_usd}
                </span>
              ) : null}

              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold tabular-nums ${
                  slaSemaphore === "VERDE"
                    ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                    : slaSemaphore === "AMARILLO"
                      ? "border-amber-500/45 bg-amber-500/15 text-amber-300"
                      : "border-rose-500/45 bg-rose-500/15 text-rose-300"
                }`}
              >
                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  SLA Art. 56 Ley 17.418: {claimDetail.sla_dias_restantes} días restantes (
                  {SLA_SEMAPHORE_LABELS[slaSemaphore]})
                </span>
              </span>
            </div>
          </section>

          {/* Layout 2 columnas Wireframe 2 */}
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            <div className="space-y-6 xl:col-span-5">
              <DamageCanvas
                claimId={claimDetail.id}
                claimDateIso={claimDetail.fecha_denuncia}
                photos={claimDetail.fotos}
                latestAssessment={latestAssessment}
                selectedPieceCode={selectedPieceCode}
                onSelectPiece={setSelectedPieceCode}
              />

              <OnboardingCompare
                onboardingPhotos={claimDetail.fotos_inspeccion_previa}
                claimReportDateIso={claimDetail.fecha_denuncia}
                latestAssessment={latestAssessment}
                flagSospechaFraude={claimDetail.flag_sospecha_fraude}
                flagAlertaExif={claimDetail.flag_alerta_exif}
                flagRequiereFosaMecanica={claimDetail.flag_requiere_fosa_mecanica}
                twinClaimId={claimDetail.twin_claim_id}
                onOpenTwinClaim={(twinId) => {
                  setActiveClaimId(twinId);
                  onSelectClaimId(twinId);
                }}
              />
            </div>

            <div className="xl:col-span-7">
              <CesviAuditPanel
                claim={claimDetail}
                userRole={userRole}
                liveSettlement={liveSettlement}
                selectedPieceCode={selectedPieceCode}
                onSelectPiece={setSelectedPieceCode}
                onSettlementUpdated={handleSettlementUpdated}
              />
            </div>
          </div>
        </>
      ) : isLoading ? (
        <div className="h-64 animate-pulse rounded-xl border border-slate-800 bg-slate-900/70" />
      ) : null}
    </div>
  );
}
