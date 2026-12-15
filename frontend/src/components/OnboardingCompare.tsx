import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Camera,
  CheckCircle2,
  GitCompare,
  ShieldAlert,
  ShieldCheck,
  Wrench,
  XCircle,
} from "lucide-react";

import { fetchOnboardingPhotoBlob } from "../api/client";
import {
  ANGLE_LABELS,
  formatDateAr,
  isSyntheticSeedPhotoHash,
  parseDecimalDisplay,
  PIECE_LABELS,
  type ClaimAiAssessmentSummaryResponse,
  type OnboardingPhotoResponse,
  type PieceCode,
} from "../types/domain";

interface OnboardingCompareProps {
  onboardingPhotos: OnboardingPhotoResponse[];
  claimReportDateIso: string;
  latestAssessment: ClaimAiAssessmentSummaryResponse | null;
  flagSospechaFraude: boolean;
  fraudeDesestimado?: boolean;
  flagAlertaExif: boolean;
  flagRequiereFosaMecanica: boolean;
  twinClaimId: string | null;
  hideInternalFraud?: boolean;
  canClearFraud?: boolean;
  canRejectFraud?: boolean;
  onRequestClearFraud?: () => void;
  onRequestRejectFraud?: () => void;
  onOpenTwinClaim?: (claimId: string) => void;
}

function resolvePreexistingLabel(entry: Record<string, unknown>): string {
  const rawCode = entry.codigo_pieza ?? entry.piece_id;
  if (typeof rawCode === "string" && rawCode in PIECE_LABELS) {
    return PIECE_LABELS[rawCode as PieceCode];
  }
  if (typeof entry.descripcion === "string" && entry.descripcion) {
    return entry.descripcion;
  }
  return typeof rawCode === "string" ? rawCode : "Daño previo documentado";
}

export function OnboardingCompare({
  onboardingPhotos,
  claimReportDateIso,
  latestAssessment,
  flagSospechaFraude,
  fraudeDesestimado = false,
  flagAlertaExif,
  flagRequiereFosaMecanica,
  twinClaimId,
  hideInternalFraud = false,
  canClearFraud = false,
  canRejectFraud = false,
  onRequestClearFraud,
  onRequestRejectFraud,
  onOpenTwinClaim,
}: OnboardingCompareProps) {
  const [selectedOnboardingId, setSelectedOnboardingId] = useState<string>(
    onboardingPhotos[0]?.id ?? "",
  );
  const [onboardingImageUrl, setOnboardingImageUrl] = useState<string | null>(
    null,
  );
  const [isLoadingPhoto, setIsLoadingPhoto] = useState(false);

  useEffect(() => {
    setSelectedOnboardingId((prev) => {
      if (onboardingPhotos.some((item) => item.id === prev)) {
        return prev;
      }
      return onboardingPhotos[0]?.id ?? "";
    });
  }, [onboardingPhotos]);

  const onboarding =
    onboardingPhotos.find((item) => item.id === selectedOnboardingId) ??
    onboardingPhotos[0] ??
    null;

  const isSyntheticOnboarding = isSyntheticSeedPhotoHash(
    onboarding?.sha256_hash,
  );

  useEffect(() => {
    if (!onboarding || isSyntheticOnboarding) {
      setOnboardingImageUrl(null);
      setIsLoadingPhoto(false);
      return;
    }

    const controller = new AbortController();
    let objectUrl: string | null = null;
    setIsLoadingPhoto(true);

    fetchOnboardingPhotoBlob(
      onboarding.vehiculo_id,
      onboarding.id,
      controller.signal,
    )
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        objectUrl = URL.createObjectURL(res.blob);
        setOnboardingImageUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setOnboardingImageUrl(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoadingPhoto(false);
        }
      });

    return () => {
      controller.abort();
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [onboarding, isSyntheticOnboarding]);

  const preexistingItems = onboarding?.danos_preexistentes_json ?? [];
  const hasOnboardingPreexisting = preexistingItems.length > 0;

  const detections = latestAssessment?.detecciones ?? [];
  const preexistingDetections = detections.filter(
    (d) => d.presente_en_inspeccion_previa,
  );
  const newDamageDetections = detections.filter(
    (d) =>
      !d.presente_en_inspeccion_previa &&
      d.accion_tecnica_prescrita !== "SIN_DANO_NO_INTERVENIR",
  );

  const maxCosine = parseDecimalDisplay(
    latestAssessment?.max_cosine_similarity,
    0,
  );
  const isDuplicateFraud =
    flagSospechaFraude ||
    (!fraudeDesestimado &&
      (Boolean(latestAssessment?.duplicate_detected) || maxCosine >= 0.88));
  const isClearedFalsePositive = fraudeDesestimado && !flagSospechaFraude;

  const effectiveTwinId =
    latestAssessment?.twin_claim_id ?? twinClaimId ?? null;

  return (
    <section
      aria-labelledby="onboarding-compare-heading"
      className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3.5"
    >
      <div className="flex items-center gap-2">
        <GitCompare className="h-4 w-4 text-sky-400" aria-hidden="true" />
        <h2
          id="onboarding-compare-heading"
          className="text-xs font-semibold uppercase tracking-wider text-slate-200"
        >
          Comparativa contra alta de póliza
        </h2>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-200">
              Alta ({formatDateAr(onboarding?.tomada_en)})
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                hasOnboardingPreexisting
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-emerald-500/15 text-emerald-300"
              }`}
            >
              {hasOnboardingPreexisting ? "Con daño previo" : "Sin daños"}
            </span>
          </div>

          {onboarding ? (
            <div className="space-y-2">
              {onboardingPhotos.length > 1 ? (
                <div className="flex flex-wrap gap-1">
                  {onboardingPhotos.map((item, idx) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setSelectedOnboardingId(item.id)}
                      className={`rounded border px-2 py-0.5 text-[10px] font-medium transition-colors ${
                        item.id === onboarding.id
                          ? "border-sky-500/50 bg-sky-500/20 text-sky-200"
                          : "border-slate-700 bg-[#111827] text-slate-300 hover:border-slate-600"
                      }`}
                    >
                      {idx + 1}. {ANGLE_LABELS[item.angulo]}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-slate-300">
                  Vista: {ANGLE_LABELS[onboarding.angulo]}
                </p>
              )}

              <div className="overflow-hidden rounded-lg border border-slate-800 bg-[#070c17]">
                {onboardingImageUrl ? (
                  <img
                    src={onboardingImageUrl}
                    alt={`Inspección previa ${ANGLE_LABELS[onboarding.angulo]}`}
                    className="aspect-square w-full object-contain"
                  />
                ) : (
                  <div className="flex aspect-video w-full flex-col items-center justify-center gap-1.5 p-3 text-center">
                    <Camera
                      className="h-5 w-5 text-slate-500"
                      aria-hidden="true"
                    />
                    <span className="text-[11px] text-slate-400">
                      {isSyntheticOnboarding
                        ? "Registro de referencia (caso demo)"
                        : isLoadingPhoto
                          ? "Cargando foto previa…"
                          : "Vista previa no disponible"}
                    </span>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-400">
              Sin inspección previa cargada.
            </p>
          )}

          {hasOnboardingPreexisting ? (
            <ul className="space-y-1 text-[11px] text-amber-200">
              {preexistingItems.map((entry, idx) => (
                <li key={idx}>• {resolvePreexistingLabel(entry)}</li>
              ))}
            </ul>
          ) : (
            <p className="text-[11px] text-slate-400">
              {onboarding?.observaciones_alta ??
                "Inspección de suscripción sin daños previos."}
            </p>
          )}
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-200">
              Siniestro ({formatDateAr(claimReportDateIso)})
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                preexistingDetections.length > 0
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-sky-500/15 text-sky-300"
              }`}
            >
              {preexistingDetections.length > 0 ? "Preexistencia" : "Daño nuevo"}
            </span>
          </div>

          <p className="text-xs text-slate-200">
            {detections.length > 0
              ? `${newDamageDetections.length} daño(s) nuevo(s) · ${preexistingDetections.length} preexistente(s)`
              : "Pendiente de análisis"}
          </p>

          <div className="flex flex-wrap gap-1.5">
            {flagRequiereFosaMecanica ? (
              <span className="inline-flex items-center gap-1 rounded border border-orange-500/45 bg-orange-500/15 px-2 py-0.5 text-[10px] font-semibold text-orange-200">
                <Wrench className="h-3 w-3" aria-hidden="true" />
                <span>Requiere inspección en fosa mecánica</span>
              </span>
            ) : null}
            {!hideInternalFraud && flagAlertaExif ? (
              <span className="inline-flex items-center gap-1 rounded border border-amber-500/45 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                <span>Foto con metadatos inconsistentes</span>
              </span>
            ) : null}
            {!flagRequiereFosaMecanica && (hideInternalFraud || !flagAlertaExif) ? (
              <p className="text-[11px] text-slate-400">
                Sin inconsistencias de captura ni alertas de chasis.
              </p>
            ) : null}
          </div>
        </article>
      </div>

      {/* Banner Antifraude limpio en lenguaje asegurador (oculto para TALLER) */}
      {!hideInternalFraud ? (
        <div
          data-testid="pgvector-screening-banner"
          className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 text-xs ${
            isDuplicateFraud
              ? "border-rose-500/50 bg-rose-950/35 text-rose-100"
              : isClearedFalsePositive
                ? "border-amber-500/45 bg-amber-950/30 text-amber-100"
                : "border-emerald-500/40 bg-emerald-950/25 text-emerald-100"
          }`}
        >
          <div className="flex items-center gap-2 font-semibold">
            {isDuplicateFraud ? (
              <>
                <ShieldAlert className="h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
                <span className="text-rose-200">
                  Alerta: fotografía reutilizada de otro siniestro
                </span>
              </>
            ) : isClearedFalsePositive ? (
              <>
                <ShieldCheck className="h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
                <span className="text-amber-100">
                  Coincidencia revisada y desestimada por Gerencia Antifraude
                </span>
              </>
            ) : (
              <>
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
                <span className="text-emerald-200">
                  Fotografía original — Sin coincidencias en otros siniestros
                </span>
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {isDuplicateFraud && canClearFraud && onRequestClearFraud ? (
              <button
                type="button"
                onClick={onRequestClearFraud}
                className="inline-flex items-center gap-1 rounded-lg border border-amber-400/50 bg-amber-500/20 px-2.5 py-1 text-[11px] font-semibold text-amber-100 hover:bg-amber-500/30"
              >
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Desestimar falso positivo</span>
              </button>
            ) : null}

            {isDuplicateFraud && canRejectFraud && onRequestRejectFraud ? (
              <button
                type="button"
                onClick={onRequestRejectFraud}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-400/55 bg-rose-500/20 px-2.5 py-1 text-[11px] font-semibold text-rose-100 hover:bg-rose-500/30"
              >
                <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Confirmar fraude y rechazar</span>
              </button>
            ) : null}

            {(isDuplicateFraud || isClearedFalsePositive) &&
            effectiveTwinId &&
            onOpenTwinClaim ? (
              <button
                type="button"
                onClick={() => onOpenTwinClaim(effectiveTwinId)}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${
                  isDuplicateFraud
                    ? "border-rose-400/50 bg-rose-500/20 text-rose-100 hover:bg-rose-500/30"
                    : "border-amber-400/45 bg-amber-500/15 text-amber-100 hover:bg-amber-500/25"
                }`}
              >
                <span>Ver siniestro gemelo</span>
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
