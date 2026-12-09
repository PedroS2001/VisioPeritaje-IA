import { useId, useRef, useState, type ChangeEvent } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  RotateCcw,
  Sparkles,
  Sun,
  Trash2,
  Upload,
} from "lucide-react";

import { formatBytes, type AnguloFoto } from "../types/domain";
import {
  BRIGHTNESS_THRESHOLD,
  compressAndValidateImage,
  createDemoBlurryPhotoFile,
  createDemoSharpPhotoFile,
  LAPLACIAN_THRESHOLD,
  type CompressedImageResult,
} from "../utils/imageCompressor";

export interface CaptureStepDefinition {
  stepNumber: number;
  angulo: AnguloFoto;
  shortLabel: string;
  title: string;
  distanceHint: string;
  alignmentHint: string;
}

export const CAPTURE_STEPS: CaptureStepDefinition[] = [
  {
    stepNumber: 1,
    angulo: "FRONTAL",
    shortLabel: "Foto 1: Frontal",
    title: "Frente, Paragolpes y Ópticas",
    distanceHint: "Distancia: 2.5 m",
    alignmentHint: "Alinee el paragolpes delantero y ambas ópticas dentro del marco.",
  },
  {
    stepNumber: 2,
    angulo: "LATERAL_IZQ",
    shortLabel: "Foto 2: Lat. Izq",
    title: "Lateral Delantero Izq.",
    distanceHint: "Distancia: 2.5 m",
    alignmentHint: "Encuadre guardabarros, puerta delantera e izquierda completa.",
  },
  {
    stepNumber: 3,
    angulo: "LATERAL_DER",
    shortLabel: "Foto 3: Lat. Der",
    title: "Lateral Derecho / Tras.",
    distanceHint: "Distancia: 2.5 m",
    alignmentHint: "Encuadre el lateral derecho para descarte de daños cruzados.",
  },
  {
    stepNumber: 4,
    angulo: "DETALLE_DANO",
    shortLabel: "Foto 4: Detalle",
    title: "Detalle del Daño (50 cm)",
    distanceHint: "Distancia: 0.5 m",
    alignmentHint: "Enfoque perpendicular sobre la abolladura o nervio afectado.",
  },
  {
    stepNumber: 5,
    angulo: "TABLERO_KM",
    shortLabel: "Foto 5: Tablero",
    title: "Tablero Km / Documentación",
    distanceHint: "Distancia: 0.4 m",
    alignmentHint: "Capture odómetro legible y sin reflejos sobre el cristal.",
  },
];

export type CapturedPhotoMap = Partial<Record<AnguloFoto, CompressedImageResult>>;

interface GuidedCameraProps {
  claimLabel: string;
  capturedByAngle: CapturedPhotoMap;
  allowBypassEdgeBlock: boolean;
  onToggleBypassEdgeBlock: (allowed: boolean) => void;
  onCapturePhoto: (angulo: AnguloFoto, result: CompressedImageResult) => void;
  onRemovePhoto: (angulo: AnguloFoto) => void;
  disabled?: boolean;
}

function StepVehicleSilhouette({ angulo }: { angulo: AnguloFoto }) {
  if (angulo === "FRONTAL") {
    return (
      <svg
        viewBox="0 0 360 210"
        className="h-44 w-full max-w-[320px]"
        aria-label="Silueta guía frontal del vehículo"
      >
        <path
          d="M72 135 L95 72 L135 46 L225 46 L265 72 L288 135 L288 164 L258 164 L258 152 L102 152 L102 164 L72 164 Z"
          fill="rgba(51,65,85,0.45)"
          stroke="#94a3b8"
          strokeWidth="2.2"
        />
        <path
          d="M108 74 L138 52 L222 52 L252 74 Z"
          fill="rgba(15,23,42,0.75)"
          stroke="#38bdf8"
          strokeWidth="1.6"
        />
        <rect
          x="84"
          y="108"
          width="36"
          height="18"
          rx="4"
          fill="rgba(56,189,248,0.35)"
          stroke="#38bdf8"
          strokeWidth="1.8"
        />
        <rect
          x="240"
          y="108"
          width="36"
          height="18"
          rx="4"
          fill="rgba(56,189,248,0.35)"
          stroke="#38bdf8"
          strokeWidth="1.8"
        />
        <rect
          x="136"
          y="112"
          width="88"
          height="22"
          rx="4"
          fill="rgba(15,23,42,0.8)"
          stroke="#64748b"
          strokeWidth="1.5"
        />
        <rect
          x="118"
          y="14"
          width="124"
          height="22"
          rx="6"
          fill="#0f172a"
          stroke="#475569"
        />
        <text
          x="180"
          y="29"
          textAnchor="middle"
          fill="#e2e8f0"
          fontSize="10"
          fontWeight="600"
        >
          Capot / Frente
        </text>
      </svg>
    );
  }

  if (angulo === "DETALLE_DANO") {
    return (
      <svg
        viewBox="0 0 360 210"
        className="h-44 w-full max-w-[320px]"
        aria-label="Retícula guía de detalle a 50 cm"
      >
        <rect
          x="64"
          y="34"
          width="232"
          height="142"
          rx="12"
          fill="rgba(30,41,59,0.45)"
          stroke="#38bdf8"
          strokeWidth="2"
          strokeDasharray="8 5"
        />
        <line x1="180" y1="24" x2="180" y2="186" stroke="#38bdf8" strokeWidth="1" strokeDasharray="4 4" />
        <line x1="54" y1="105" x2="306" y2="105" stroke="#38bdf8" strokeWidth="1" strokeDasharray="4 4" />
        <circle cx="180" cy="105" r="34" fill="rgba(244,63,94,0.16)" stroke="#fb7185" strokeWidth="2" />
        <text x="180" y="109" textAnchor="middle" fill="#fecdd3" fontSize="11" fontWeight="700">
          Zona de Impacto
        </text>
      </svg>
    );
  }

  if (angulo === "TABLERO_KM") {
    return (
      <svg
        viewBox="0 0 360 210"
        className="h-44 w-full max-w-[320px]"
        aria-label="Guía de tablero y odómetro"
      >
        <rect
          x="52"
          y="36"
          width="256"
          height="138"
          rx="20"
          fill="rgba(30,41,59,0.55)"
          stroke="#94a3b8"
          strokeWidth="2"
        />
        <circle cx="122" cy="105" r="38" fill="rgba(15,23,42,0.8)" stroke="#38bdf8" strokeWidth="2" />
        <circle cx="238" cy="105" r="38" fill="rgba(15,23,42,0.8)" stroke="#38bdf8" strokeWidth="2" />
        <rect x="152" y="128" width="56" height="20" rx="4" fill="#0b1120" stroke="#34d399" />
        <text x="180" y="142" textAnchor="middle" fill="#6ee7b7" fontSize="10" fontFamily="monospace">
          048.210 km
        </text>
      </svg>
    );
  }

  const flip = angulo === "LATERAL_DER";
  return (
    <svg
      viewBox="0 0 360 210"
      className="h-44 w-full max-w-[320px]"
      aria-label="Silueta guía lateral del vehículo"
    >
      <g transform={flip ? "translate(360,0) scale(-1,1)" : undefined}>
        <ellipse cx="180" cy="164" rx="115" ry="12" fill="rgba(2,6,23,0.7)" />
        <path
          d="M52 142 L68 106 L124 94 L182 56 L262 56 L296 96 L306 142 Z"
          fill="rgba(71,85,105,0.45)"
          stroke="#cbd5e1"
          strokeWidth="2.2"
        />
        <path
          d="M134 94 L184 62 L254 62 L278 94 Z"
          fill="rgba(15,23,42,0.65)"
          stroke="#38bdf8"
          strokeWidth="1.6"
        />
        <path
          d="M66 108 L84 102 L82 118 L64 118 Z"
          fill="rgba(56,189,248,0.5)"
          stroke="#7dd3fc"
          strokeWidth="1.4"
        />
        <circle cx="102" cy="144" r="22" fill="#0f172a" stroke="#94a3b8" strokeWidth="3" />
        <circle cx="102" cy="144" r="10" fill="#1e293b" stroke="#64748b" strokeWidth="1.5" />
        <circle cx="258" cy="144" r="22" fill="#0f172a" stroke="#94a3b8" strokeWidth="3" />
        <circle cx="258" cy="144" r="10" fill="#1e293b" stroke="#64748b" strokeWidth="1.5" />
      </g>

      <rect
        x="118"
        y="16"
        width="124"
        height="22"
        rx="6"
        fill="#0f172a"
        stroke="#475569"
      />
      <text x="180" y="31" textAnchor="middle" fill="#e2e8f0" fontSize="10" fontWeight="600">
        Capot / Parabrisas
      </text>

      <rect
        x="68"
        y="80"
        width="128"
        height="22"
        rx="6"
        fill="rgba(127,29,29,0.85)"
        stroke="#f87171"
      />
      <text x="132" y="95" textAnchor="middle" fill="#fee2e2" fontSize="9.5" fontWeight="600">
        [X] Guardabarros Delantero
      </text>

      <rect
        x="196"
        y="112"
        width="104"
        height="22"
        rx="6"
        fill="rgba(12,74,110,0.88)"
        stroke="#38bdf8"
      />
      <text x="248" y="127" textAnchor="middle" fill="#e0f2fe" fontSize="9.5" fontWeight="600">
        [✓] Óptica Intacta
      </text>
    </svg>
  );
}

export function GuidedCamera({
  claimLabel,
  capturedByAngle,
  allowBypassEdgeBlock,
  onToggleBypassEdgeBlock,
  onCapturePhoto,
  onRemovePhoto,
  disabled = false,
}: GuidedCameraProps) {
  const [activeIndex, setActiveIndex] = useState(0);
  const [isProcessing, setIsProcessing] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const fileInputId = useId();

  const currentStep = CAPTURE_STEPS[activeIndex];
  const currentCapture = capturedByAngle[currentStep.angulo] ?? null;

  const validCount = CAPTURE_STEPS.filter(
    (s) => capturedByAngle[s.angulo]?.edgePassed,
  ).length;
  const totalCapturedCount = CAPTURE_STEPS.filter(
    (s) => Boolean(capturedByAngle[s.angulo]),
  ).length;
  const progressPercent = Math.max(
    Math.round(((activeIndex + 1) / CAPTURE_STEPS.length) * 100),
    Math.round((totalCapturedCount / CAPTURE_STEPS.length) * 100),
  );

  const processSelectedFile = async (file: File) => {
    setIsProcessing(true);
    setLocalError(null);
    try {
      const result = await compressAndValidateImage(file);
      onCapturePhoto(currentStep.angulo, result);
    } catch (err) {
      setLocalError(
        err instanceof Error
          ? err.message
          : "No se pudo procesar la fotografía en el navegador.",
      );
    } finally {
      setIsProcessing(false);
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    event.target.value = "";
    if (!selected) {
      return;
    }
    void processSelectedFile(selected);
  };

  const handleGenerateDemoSharp = async () => {
    setIsProcessing(true);
    setLocalError(null);
    try {
      const demoFile = await createDemoSharpPhotoFile(currentStep.angulo);
      const result = await compressAndValidateImage(demoFile);
      onCapturePhoto(currentStep.angulo, result);
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Error al generar captura demo.",
      );
    } finally {
      setIsProcessing(false);
    }
  };

  const handleGenerateDemoBlurry = async () => {
    setIsProcessing(true);
    setLocalError(null);
    try {
      const blurryFile = await createDemoBlurryPhotoFile();
      const result = await compressAndValidateImage(blurryFile);
      onCapturePhoto(currentStep.angulo, result);
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Error al generar prueba borrosa.",
      );
    } finally {
      setIsProcessing(false);
    }
  };

  const sharpnessLabel = currentCapture
    ? currentCapture.isSharpOk
      ? `Enfocado (${currentCapture.laplacianVariance})`
      : `Borrosa (${currentCapture.laplacianVariance} ≤ ${LAPLACIAN_THRESHOLD})`
    : "Enfocado (Lapl. > 100)";

  const brightnessLabel = currentCapture
    ? currentCapture.isBrightnessOk
      ? `Luz: ${currentCapture.meanBrightness} (Óptima)`
      : `Luz baja: ${currentCapture.meanBrightness}`
    : "Luz: 185 lux (Óptima)";

  return (
    <section
      aria-labelledby="guided-camera-heading"
      className="mx-auto w-full max-w-md rounded-[1.5rem] border border-slate-700/80 bg-[#0d1526] p-4 shadow-2xl"
    >
      <div className="flex items-center justify-between gap-2 border-b border-slate-800 pb-3">
        <div>
          <p
            id="guided-camera-heading"
            className="text-sm font-semibold text-white"
          >
            VisioPeritaje Móvil
          </p>
          <p className="text-[11px] text-slate-400">
            Asistente Guiado · Compresión WebP 1024×1024
          </p>
        </div>
        <span className="rounded-md border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 font-mono text-xs font-semibold text-sky-300">
          {claimLabel}
        </span>
      </div>

      <div className="mt-3 space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-semibold text-sky-300">
            PASO {currentStep.stepNumber} DE {CAPTURE_STEPS.length}:{" "}
            <span className="text-slate-100">{currentStep.title}</span>
          </span>
          <span className="tabular-nums text-slate-400">
            {progressPercent}% Completado
          </span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            className="h-full rounded-full bg-sky-400 transition-all"
            style={{ width: `${progressPercent}%` }}
          />
        </div>
      </div>

      <div className="relative mt-4 rounded-2xl border-2 border-dashed border-sky-500/50 bg-[#080e1c] p-3">
        <div className="mb-2 flex items-center justify-center">
          <span className="rounded-full bg-sky-500 px-3 py-0.5 text-[10px] font-bold uppercase tracking-wider text-slate-950">
            Silueta guía en pantalla (Alinear vehículo)
          </span>
        </div>

        <div className="mb-3 flex flex-wrap gap-1.5 text-[11px]">
          <span
            className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 ${
              currentCapture && !currentCapture.isBrightnessOk
                ? "border-amber-500/45 bg-amber-950/50 text-amber-200"
                : "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
            }`}
          >
            <Sun className="h-3 w-3" aria-hidden="true" />
            <span>{brightnessLabel}</span>
          </span>

          <span className="rounded-md border border-emerald-500/40 bg-emerald-950/40 px-2 py-0.5 text-emerald-300">
            ✓ {currentStep.distanceHint}
          </span>

          <span
            className={`rounded-md border px-2 py-0.5 ${
              currentCapture && !currentCapture.isSharpOk
                ? "border-rose-500/45 bg-rose-950/50 text-rose-200"
                : "border-sky-500/40 bg-sky-950/40 text-sky-200"
            }`}
          >
            {sharpnessLabel}
          </span>
        </div>

        <div className="flex min-h-[190px] items-center justify-center overflow-hidden rounded-xl border border-slate-800/80 bg-[#0b1120] p-2">
          {currentCapture ? (
            <div className="relative w-full">
              <img
                src={currentCapture.previewUrl}
                alt={`Vista previa WebP ${currentStep.title}`}
                className="mx-auto max-h-52 w-full rounded-lg object-contain"
              />
              <span className="absolute bottom-2 right-2 rounded bg-slate-950/85 px-2 py-0.5 font-mono text-[10px] text-sky-300">
                1024×1024 WebP · {formatBytes(currentCapture.compressedBytes)}
              </span>
            </div>
          ) : (
            <div className="flex flex-col items-center text-center">
              <StepVehicleSilhouette angulo={currentStep.angulo} />
              <p className="mt-1 text-[11px] text-slate-400">
                {currentStep.alignmentHint}
              </p>
            </div>
          )}
        </div>

        <div
          data-testid="edge-validation-card"
          className={`mt-3 rounded-xl border p-3 text-xs ${
            !currentCapture
              ? "border-slate-700 bg-[#0b1120] text-slate-300"
              : currentCapture.edgePassed
                ? "border-emerald-500/45 bg-emerald-950/25 text-emerald-100"
                : "border-rose-500/50 bg-rose-950/35 text-rose-100"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 font-bold uppercase tracking-wide">
              {!currentCapture ? (
                <>
                  <Sparkles className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                  <span>Validación Edge en Dispositivo</span>
                </>
              ) : currentCapture.edgePassed ? (
                <>
                  <CheckCircle2
                    className="h-4 w-4 text-emerald-400"
                    aria-hidden="true"
                  />
                  <span className="text-emerald-300">
                    Validación Edge · Filtro Local Aprobado
                  </span>
                </>
              ) : (
                <>
                  <AlertTriangle
                    className="h-4 w-4 text-rose-400"
                    aria-hidden="true"
                  />
                  <span className="text-rose-300">
                    Foto Rechazada en Borde — Recapturar
                  </span>
                </>
              )}
            </span>

            {currentCapture ? (
              <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-sky-300">
                -{currentCapture.savingsPercent}% peso
              </span>
            ) : null}
          </div>

          {currentCapture ? (
            <div className="mt-2 grid grid-cols-2 gap-2 text-[11px]">
              <div>
                <p className="text-slate-400">Nitidez / Brillo</p>
                <p className="font-mono font-semibold">
                  Lapl. {currentCapture.laplacianVariance} / {LAPLACIAN_THRESHOLD} ·
                  Luz {currentCapture.meanBrightness} / {BRIGHTNESS_THRESHOLD}
                </p>
              </div>
              <div>
                <p className="text-slate-400">Compresión WebP Cliente</p>
                <p className="font-mono font-semibold text-sky-300">
                  {formatBytes(currentCapture.originalBytes)} →{" "}
                  {formatBytes(currentCapture.compressedBytes)}
                </p>
              </div>
              {currentCapture.warnings.length > 0 ? (
                <div className="col-span-2 rounded-lg border border-rose-500/35 bg-rose-950/50 p-2 text-rose-200">
                  {currentCapture.warnings.map((w) => (
                    <p key={w}>• {w}</p>
                  ))}
                </div>
              ) : null}
            </div>
          ) : (
            <p className="mt-1.5 text-[11px] text-slate-400">
              Pre-escala a 1024×1024 WebP en navegador y verifica nitidez antes de consumir ancho de banda.
            </p>
          )}
        </div>
      </div>

      {localError ? (
        <p
          role="alert"
          className="mt-3 rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
        >
          {localError}
        </p>
      ) : null}

      <input
        id={fileInputId}
        ref={fileInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        capture="environment"
        disabled={disabled || isProcessing}
        onChange={handleFileChange}
        className="visually-hidden"
      />

      <div className="mt-4 flex flex-col items-center gap-3">
        <div className="flex w-full items-center justify-center gap-3">
          <button
            type="button"
            disabled={disabled || isProcessing}
            onClick={() => fileInputRef.current?.click()}
            aria-label={`Capturar o seleccionar archivo para ${currentStep.title}`}
            className="flex h-16 w-16 items-center justify-center rounded-full border-4 border-sky-400 bg-white text-slate-950 shadow-[0_0_24px_rgba(56,189,248,0.45)] transition-transform hover:scale-105 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Camera className="h-7 w-7" aria-hidden="true" />
          </button>
        </div>

        <div className="flex w-full flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            disabled={disabled || isProcessing}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
          >
            <Upload className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{currentCapture ? "Reemplazar foto" : "Subir archivo"}</span>
          </button>

          <button
            type="button"
            disabled={disabled || isProcessing}
            onClick={() => void handleGenerateDemoSharp()}
            data-testid="demo-sharp-photo-btn"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Foto nítida demo</span>
          </button>

          <button
            type="button"
            disabled={disabled || isProcessing}
            onClick={() => void handleGenerateDemoBlurry()}
            data-testid="demo-blurry-photo-btn"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Probar foto borrosa</span>
          </button>

          {currentCapture ? (
            <button
              type="button"
              disabled={disabled || isProcessing}
              onClick={() => onRemovePhoto(currentStep.angulo)}
              className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Quitar</span>
            </button>
          ) : null}
        </div>
      </div>

      {currentCapture && !currentCapture.edgePassed ? (
        <label className="mt-3 flex cursor-pointer items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-950/25 p-2.5 text-[11px] text-amber-200">
          <input
            type="checkbox"
            checked={allowBypassEdgeBlock}
            onChange={(e) => onToggleBypassEdgeBlock(e.target.checked)}
            className="mt-0.5"
          />
          <span>
            Modo auditoría: permitir enviar esta foto rechazada al servidor para verificar la barrera
            forense <strong>HTTP 422</strong> de OpenCV (costo IA USD 0).
          </span>
        </label>
      ) : null}

      <div
        aria-label="Pasos de captura guiada"
        className="mt-4 grid grid-cols-5 gap-1.5"
      >
        {CAPTURE_STEPS.map((step, idx) => {
          const cap = capturedByAngle[step.angulo];
          const isCurrent = idx === activeIndex;
          let style = "border-slate-800 bg-[#0b1120] text-slate-400";
          let statusLine = "○ Pendiente";

          if (cap?.edgePassed) {
            style = "border-emerald-500/50 bg-emerald-950/35 text-emerald-300";
            statusLine = "✓ Capturada";
          } else if (cap && !cap.edgePassed) {
            style = "border-rose-500/55 bg-rose-950/40 text-rose-300";
            statusLine = "! Revisar";
          } else if (isCurrent) {
            style = "border-sky-400 bg-sky-500/15 text-sky-200";
            statusLine = "• En curso";
          }

          return (
            <button
              key={step.angulo}
              type="button"
              onClick={() => setActiveIndex(idx)}
              className={`rounded-lg border px-1.5 py-2 text-center text-[10px] leading-tight transition-colors ${style} ${
                isCurrent ? "ring-1 ring-sky-400" : ""
              }`}
            >
              <span className="block truncate font-semibold">
                {step.shortLabel.replace("Foto ", "F")}
              </span>
              <span className="mt-0.5 block truncate">{statusLine}</span>
            </button>
          );
        })}
      </div>

      <p className="mt-2 text-center text-[11px] text-slate-400">
        {validCount} de {CAPTURE_STEPS.length} ángulos aprobados en borde · {totalCapturedCount} cargados
      </p>
    </section>
  );
}
