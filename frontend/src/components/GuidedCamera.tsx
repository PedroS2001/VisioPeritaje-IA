import { useId, useRef, useState, type ChangeEvent } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  RotateCcw,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";

import { formatBytes, type AnguloFoto } from "../types/domain";
import {
  compressAndValidateImage,
  createDemoBlurryPhotoFile,
  createDemoSharpPhotoFile,
  type CompressedImageResult,
} from "../utils/imageCompressor";
import { VehicleSilhouetteOverlay } from "./VehicleSilhouetteOverlay";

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
    shortLabel: "Frontal",
    title: "Frente y ópticas",
    distanceHint: "~2,5 m",
    alignmentHint: "Alineá el paragolpes delantero y ambas ópticas dentro del marco.",
  },
  {
    stepNumber: 2,
    angulo: "LATERAL_IZQ",
    shortLabel: "Lat. Izq",
    title: "Lateral izquierdo",
    distanceHint: "~2,5 m",
    alignmentHint: "Encuadrá guardabarros y puertas del lateral izquierdo.",
  },
  {
    stepNumber: 3,
    angulo: "LATERAL_DER",
    shortLabel: "Lat. Der",
    title: "Lateral derecho",
    distanceHint: "~2,5 m",
    alignmentHint: "Encuadrá el lateral derecho completo para descarte cruzado.",
  },
  {
    stepNumber: 4,
    angulo: "DETALLE_DANO",
    shortLabel: "Detalle",
    title: "Detalle del daño",
    distanceHint: "~0,5 m",
    alignmentHint: "Enfocá de frente la zona afectada o nervio de chapa.",
  },
  {
    stepNumber: 5,
    angulo: "TABLERO_KM",
    shortLabel: "Tablero",
    title: "Tablero y kilometraje",
    distanceHint: "~0,4 m",
    alignmentHint: "Capturá el odómetro legible sin reflejos sobre el cristal.",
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
  const progressPercent = Math.round(
    ((activeIndex + 1) / CAPTURE_STEPS.length) * 100,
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

  return (
    <section
      aria-labelledby="guided-camera-heading"
      className="mx-auto w-full max-w-md rounded-2xl border border-slate-800 bg-[#0d1526] p-4 shadow-xl space-y-3.5"
    >
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2 text-xs">
          <h2 id="guided-camera-heading" className="font-semibold text-white">
            Paso {currentStep.stepNumber}/5 · {currentStep.title}
          </h2>
          <span className="font-mono text-[11px] font-medium text-sky-300">
            {claimLabel} · {validCount}/5 listas
          </span>
        </div>
        <div className="h-1 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            className="h-full rounded-full bg-sky-400 transition-all"
            style={{ width: `${progressPercent}%` }}
          />
        </div>
      </div>

      <div className="space-y-2">
        <div
          className={`flex min-h-[210px] items-center justify-center overflow-hidden rounded-xl border border-slate-800 ${
            currentCapture ? "bg-[#0b1120] p-2" : "bg-black p-0"
          }`}
        >
          {currentCapture ? (
            <img
              src={currentCapture.previewUrl}
              alt={`Vista previa ${currentStep.title}`}
              className="mx-auto max-h-56 w-full rounded-lg object-contain"
            />
          ) : (
            <VehicleSilhouetteOverlay angulo={currentStep.angulo} />
          )}
        </div>

        {!currentCapture ? (
          <p className="text-center text-xs text-slate-400">
            {currentStep.alignmentHint} ({currentStep.distanceHint})
          </p>
        ) : null}
      </div>

      {currentCapture ? (
        <div
          data-testid="edge-validation-card"
          className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 text-xs ${
            currentCapture.edgePassed
              ? "border-emerald-500/45 bg-emerald-950/25 text-emerald-200"
              : "border-rose-500/50 bg-rose-950/35 text-rose-100"
          }`}
        >
          {currentCapture.edgePassed ? (
            <>
              <span className="flex items-center gap-2 font-medium">
                <CheckCircle2
                  className="h-4 w-4 shrink-0 text-emerald-400"
                  aria-hidden="true"
                />
                <span>
                  Foto lista · {formatBytes(currentCapture.originalBytes)} →{" "}
                  {formatBytes(currentCapture.compressedBytes)} (-
                  {currentCapture.savingsPercent}%)
                </span>
              </span>
            </>
          ) : (
            <div className="flex items-start gap-2">
              <AlertTriangle
                className="mt-0.5 h-4 w-4 shrink-0 text-rose-400"
                aria-hidden="true"
              />
              <div>
                <p className="font-semibold text-rose-200">
                  Foto borrosa o muy oscura — volvé a sacarla con mejor luz.
                </p>
                <p className="mt-0.5 text-[11px] text-rose-200/80">
                  Mantené firme el teléfono y enfocá el daño antes de capturar.
                </p>
              </div>
            </div>
          )}
        </div>
      ) : null}

      {localError ? (
        <p
          role="alert"
          className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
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

      <div className="flex flex-col items-center gap-3 pt-1">
        <button
          type="button"
          disabled={disabled || isProcessing}
          onClick={() => fileInputRef.current?.click()}
          aria-label={`Capturar o seleccionar archivo para ${currentStep.title}`}
          className="flex h-14 w-14 items-center justify-center rounded-full border-4 border-sky-400 bg-white text-slate-950 shadow-[0_0_20px_rgba(56,189,248,0.35)] transition-transform hover:scale-105 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Camera className="h-6 w-6" aria-hidden="true" />
        </button>

        <div className="flex flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            disabled={disabled || isProcessing}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
          >
            <Upload className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{currentCapture ? "Reemplazar" : "Subir archivo"}</span>
          </button>

          {currentCapture ? (
            <button
              type="button"
              disabled={disabled || isProcessing}
              onClick={() => onRemovePhoto(currentStep.angulo)}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Quitar</span>
            </button>
          ) : null}
        </div>
      </div>

      <div
        aria-label="Pasos de captura guiada"
        className="grid grid-cols-5 gap-1"
      >
        {CAPTURE_STEPS.map((step, idx) => {
          const cap = capturedByAngle[step.angulo];
          const isCurrent = idx === activeIndex;
          let style = "border-slate-800 bg-[#0b1120] text-slate-400";
          let statusIcon = "○";

          if (cap?.edgePassed) {
            style = "border-emerald-500/50 bg-emerald-950/35 text-emerald-300";
            statusIcon = "✓";
          } else if (cap && !cap.edgePassed) {
            style = "border-rose-500/55 bg-rose-950/40 text-rose-300";
            statusIcon = "!";
          } else if (isCurrent) {
            style = "border-sky-400 bg-sky-500/15 text-sky-200";
            statusIcon = "•";
          }

          return (
            <button
              key={step.angulo}
              type="button"
              onClick={() => setActiveIndex(idx)}
              className={`rounded-lg border px-1 py-1.5 text-center text-[11px] leading-tight transition-colors ${style} ${
                isCurrent ? "ring-1 ring-sky-400" : ""
              }`}
            >
              <span className="block truncate font-semibold">{step.shortLabel}</span>
              <span className="mt-0.5 block text-[10px]">{statusIcon}</span>
            </button>
          );
        })}
      </div>

      {/* Herramientas de prueba colapsadas para no recargar la cámara */}
      <details className="ui-details rounded-lg border border-slate-800 bg-[#0b1120] px-3 py-2 text-xs text-slate-300">
        <summary className="text-[11px] font-medium text-slate-400 hover:text-slate-200">
          Herramientas de prueba
        </summary>
        <div className="mt-2.5 space-y-2.5">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={disabled || isProcessing}
              onClick={() => void handleGenerateDemoSharp()}
              data-testid="demo-sharp-photo-btn"
              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Foto nítida demo</span>
            </button>

            <button
              type="button"
              disabled={disabled || isProcessing}
              onClick={() => void handleGenerateDemoBlurry()}
              data-testid="demo-blurry-photo-btn"
              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Probar foto borrosa</span>
            </button>
          </div>

          {currentCapture && !currentCapture.edgePassed ? (
            <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-950/25 p-2 text-[11px] text-amber-200">
              <input
                type="checkbox"
                checked={allowBypassEdgeBlock}
                onChange={(e) => onToggleBypassEdgeBlock(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                Modo auditoría: enviar esta foto rechazada para probar validación del
                servidor.
              </span>
            </label>
          ) : null}
        </div>
      </details>
    </section>
  );
}
