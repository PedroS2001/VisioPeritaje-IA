import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  GitCompare,
  ShieldAlert,
  Wrench,
} from "lucide-react";

import {
  ANGLE_LABELS,
  formatDateAr,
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
  flagAlertaExif: boolean;
  flagRequiereFosaMecanica: boolean;
  twinClaimId: string | null;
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
  flagAlertaExif,
  flagRequiereFosaMecanica,
  twinClaimId,
  onOpenTwinClaim,
}: OnboardingCompareProps) {
  const onboarding = onboardingPhotos[0] ?? null;
  const preexistingItems = onboarding?.danos_preexistentes_json ?? [];
  const hasOnboardingPreexisting = preexistingItems.length > 0;

  const detections = latestAssessment?.detecciones ?? [];
  const preexistingDetections = detections.filter(
    (d) => d.presente_en_inspeccion_previa,
  );
  const newDamageDetections = detections.filter(
    (d) => !d.presente_en_inspeccion_previa && d.accion_tecnica_prescrita !== "SIN_DANO_NO_INTERVENIR",
  );

  const maxCosine = parseDecimalDisplay(
    latestAssessment?.max_cosine_similarity,
    0,
  );
  const cosinePct = Math.min(100, Math.max(0, Math.round(maxCosine * 100)));
  const isDuplicateFraud =
    flagSospechaFraude ||
    Boolean(latestAssessment?.duplicate_detected) ||
    maxCosine >= 0.88;

  const effectiveTwinId =
    latestAssessment?.twin_claim_id ?? twinClaimId ?? null;

  return (
    <section
      aria-labelledby="onboarding-compare-heading"
      className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-4"
    >
      <div className="flex items-center gap-2">
        <GitCompare className="h-4 w-4 text-sky-400" aria-hidden="true" />
        <h2
          id="onboarding-compare-heading"
          className="text-xs font-semibold uppercase tracking-wider text-slate-200"
        >
          Comparativa vs Alta de Póliza (Control de Preexistencias)
        </h2>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-200">
              Alta de Póliza ({formatDateAr(onboarding?.tomada_en)})
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                hasOnboardingPreexisting
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-emerald-500/15 text-emerald-300"
              }`}
            >
              {hasOnboardingPreexisting ? "Preexistencia Registrada" : "Sano"}
            </span>
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#111827] p-3 text-center">
            {onboarding ? (
              <>
                <p className="text-xs font-medium text-slate-200">
                  {hasOnboardingPreexisting
                    ? "[ Daño Preexistente Documentado ]"
                    : "[ Panel Sano Original · Óptica Impecable ]"}
                </p>
                <p className="mt-1 text-[11px] text-slate-400">
                  Ángulo: {ANGLE_LABELS[onboarding.angulo]} · SHA-256{" "}
                  <code className="font-mono">{onboarding.sha256_hash.slice(0, 10)}…</code>
                </p>
              </>
            ) : (
              <p className="text-xs text-slate-400">
                Sin fotografía de inspección previa registrada.
              </p>
            )}
          </div>

          {hasOnboardingPreexisting ? (
            <ul className="space-y-1 text-[11px] text-amber-200">
              {preexistingItems.map((entry, idx) => (
                <li key={idx}>• {resolvePreexistingLabel(entry)}</li>
              ))}
            </ul>
          ) : (
            <p className="text-[11px] text-slate-400">
              {onboarding?.observaciones_alta ??
                "Inspección de suscripción validada sin daños previos."}
            </p>
          )}
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-200">
              Siniestro Actual ({formatDateAr(claimReportDateIso)})
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                preexistingDetections.length > 0
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-rose-500/15 text-rose-300"
              }`}
            >
              {preexistingDetections.length > 0
                ? "Preexistencia Detectada"
                : "Daño Nuevo"}
            </span>
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#111827] p-3 text-center">
            <p
              className={`text-xs font-medium ${
                preexistingDetections.length > 0
                  ? "text-amber-200"
                  : "text-rose-200"
              }`}
            >
              {detections.length > 0
                ? `[ ${newDamageDetections.length} Daño(s) Nuevos · ${preexistingDetections.length} Preexistencia(s) ]`
                : "[ Pendiente de clasificación VLM ]"}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              {preexistingDetections.length > 0
                ? "Se excluyen del baremo CESVI las piezas ya dañadas al alta."
                : "Sin daño preexistente en la zona afectada."}
            </p>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {flagRequiereFosaMecanica ? (
              <span className="inline-flex items-center gap-1 rounded border border-orange-500/45 bg-orange-500/15 px-2 py-0.5 text-[10px] font-semibold text-orange-200">
                <Wrench className="h-3 w-3" aria-hidden="true" />
                <span>Requiere Fosa Mecánica (EXC-06)</span>
              </span>
            ) : null}
            {flagAlertaExif ? (
              <span className="inline-flex items-center gap-1 rounded border border-amber-500/45 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                <span>Inconsistencia EXIF (EXC-02)</span>
              </span>
            ) : null}
            {!flagRequiereFosaMecanica && !flagAlertaExif ? (
              <p className="text-[11px] text-slate-400">
                Metadatos EXIF y consistencia geométrica validados.
              </p>
            ) : null}
          </div>
        </article>
      </div>

      {/* Banner Semántica pgvector (Umbral 0.88) */}
      <div
        data-testid="pgvector-screening-banner"
        className={`rounded-xl border p-3.5 text-xs ${
          isDuplicateFraud
            ? "border-rose-500/50 bg-rose-950/35 text-rose-100"
            : "border-emerald-500/40 bg-emerald-950/25 text-emerald-100"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 font-semibold">
            {isDuplicateFraud ? (
              <>
                <ShieldAlert className="h-4 w-4 text-rose-400" aria-hidden="true" />
                <span className="text-rose-200">
                  ALERTA ANTIFRAUDE EXC-03 · FOTO RECICLADA (Similitud{" "}
                  {maxCosine.toFixed(2)} ≥ 0.88)
                </span>
              </>
            ) : (
              <>
                <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                <span className="text-emerald-200">
                  Semántica pgvector: FOTO INÉDITA (Similitud máx:{" "}
                  {maxCosine.toFixed(2)})
                </span>
              </>
            )}
          </div>

          {!isDuplicateFraud ? (
            <span className="font-semibold text-emerald-300">
              ✓ Fraude Descartado
            </span>
          ) : effectiveTwinId && onOpenTwinClaim ? (
            <button
              type="button"
              onClick={() => onOpenTwinClaim(effectiveTwinId)}
              className="inline-flex items-center gap-1 rounded-lg border border-rose-400/50 bg-rose-500/20 px-2.5 py-1 text-[11px] font-semibold text-rose-100 hover:bg-rose-500/30"
            >
              <span>Ver Siniestro Gemelo</span>
              <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          ) : null}
        </div>

        <div className="mt-2.5 space-y-1">
          <div className="relative h-2 w-full overflow-hidden rounded-full bg-slate-900">
            <div
              className={`h-full rounded-full ${
                isDuplicateFraud ? "bg-rose-500" : "bg-emerald-400"
              }`}
              style={{ width: `${cosinePct}%` }}
            />
            <span
              title="Umbral antifraude 0.88"
              className="absolute top-0 h-full w-0.5 bg-amber-300"
              style={{ left: "88%" }}
            />
          </div>
          <div className="flex justify-between text-[10px] text-slate-400">
            <span>0.00 (Inédita)</span>
            <span className="text-amber-300">Umbral EXC-03: 0.88</span>
            <span>1.00 (Idéntica)</span>
          </div>
        </div>
      </div>
    </section>
  );
}
