import { useEffect, useMemo, useRef, useState } from "react";
import { Camera, Eye, ShieldCheck } from "lucide-react";

import { fetchEvidenceImageBlob } from "../api/client";
import {
  ACTION_LABELS,
  ANGLE_LABELS,
  formatDateAr,
  isSyntheticSeedPhotoHash,
  parseDecimalDisplay,
  SEVERITY_LABELS,
  type ClaimAiAssessmentSummaryResponse,
  type ClaimAiDetectionResponse,
  type ClaimPhotoResponse,
  type PieceCode,
} from "../types/domain";

interface DamageCanvasProps {
  claimId: string;
  claimDateIso: string;
  photos: ClaimPhotoResponse[];
  latestAssessment: ClaimAiAssessmentSummaryResponse | null;
  selectedPieceCode: PieceCode | null;
  onSelectPiece: (pieceCode: PieceCode | null) => void;
}

function getBoxPalette(
  det: ClaimAiDetectionResponse,
  index: number,
  isSelected: boolean,
): {
  stroke: string;
  fill: string;
  pillBg: string;
  pillText: string;
} {
  if (det.presente_en_inspeccion_previa) {
    return {
      stroke: "#fbbf24",
      fill: isSelected ? "rgba(251, 191, 36, 0.24)" : "rgba(251, 191, 36, 0.10)",
      pillBg: "#f59e0b",
      pillText: "#0b1120",
    };
  }
  if (det.severidad_fisica === "PLIEGUE_ESTRUCTURAL_O_ROTURA") {
    return {
      stroke: "#fb7185",
      fill: isSelected ? "rgba(251, 113, 133, 0.24)" : "rgba(251, 113, 133, 0.12)",
      pillBg: "#f43f5e",
      pillText: "#ffffff",
    };
  }
  if (index % 2 === 0) {
    return {
      stroke: "#34d399",
      fill: isSelected ? "rgba(52, 211, 153, 0.24)" : "rgba(52, 211, 153, 0.10)",
      pillBg: "#10b981",
      pillText: "#052e16",
    };
  }
  return {
    stroke: "#38bdf8",
    fill: isSelected ? "rgba(56, 189, 248, 0.24)" : "rgba(56, 189, 248, 0.10)",
    pillBg: "#0ea5e9",
    pillText: "#082f49",
  };
}

function formatActionPill(det: ClaimAiDetectionResponse): string {
  const base = ACTION_LABELS[det.accion_tecnica_prescrita].toUpperCase();
  return det.requiere_reemplazo ? `ACCIÓN IA: ${base}` : `ACCIÓN IA: ${base} (NO CAMBIO)`;
}

export function DamageCanvas({
  claimId,
  claimDateIso,
  photos,
  latestAssessment,
  selectedPieceCode,
  onSelectPiece,
}: DamageCanvasProps) {
  const [selectedPhotoId, setSelectedPhotoId] = useState<string>(
    photos[0]?.id ?? "",
  );
  const [loadedImageUrl, setLoadedImageUrl] = useState<string | null>(null);
  const [isLoadingBlob, setIsLoadingBlob] = useState(false);
  const prevSelectedPieceRef = useRef<PieceCode | null>(null);

  const allDetections = useMemo(
    () => latestAssessment?.detecciones ?? [],
    [latestAssessment],
  );

  const detectionCountByPhotoId = useMemo(() => {
    const counts = new Map<string, number>();
    for (const det of allDetections) {
      if (det.foto_siniestro_id) {
        counts.set(
          det.foto_siniestro_id,
          (counts.get(det.foto_siniestro_id) ?? 0) + 1,
        );
      }
    }
    return counts;
  }, [allDetections]);

  useEffect(() => {
    prevSelectedPieceRef.current = null;
  }, [claimId]);

  useEffect(() => {
    if (photos.length === 0) {
      setSelectedPhotoId("");
      return;
    }
    setSelectedPhotoId((prev) => {
      if (photos.some((p) => p.id === prev)) {
        return prev;
      }
      const firstWithDetections = photos.find(
        (p) => (detectionCountByPhotoId.get(p.id) ?? 0) > 0,
      );
      return (firstWithDetections ?? photos[0]).id;
    });
  }, [photos, detectionCountByPhotoId]);

  useEffect(() => {
    if (selectedPieceCode === prevSelectedPieceRef.current) {
      return;
    }
    prevSelectedPieceRef.current = selectedPieceCode;
    if (!selectedPieceCode) {
      return;
    }
    const alreadyVisibleOnCurrent = allDetections.some(
      (d) =>
        d.codigo_pieza === selectedPieceCode &&
        d.foto_siniestro_id === selectedPhotoId,
    );
    if (alreadyVisibleOnCurrent) {
      return;
    }
    const targetDetection = allDetections.find(
      (d) =>
        d.codigo_pieza === selectedPieceCode &&
        Boolean(d.foto_siniestro_id) &&
        photos.some((p) => p.id === d.foto_siniestro_id),
    );
    if (targetDetection?.foto_siniestro_id) {
      setSelectedPhotoId(targetDetection.foto_siniestro_id);
    }
  }, [selectedPieceCode, allDetections, photos, selectedPhotoId]);

  const activePhoto = useMemo(
    () => photos.find((p) => p.id === selectedPhotoId) ?? photos[0] ?? null,
    [photos, selectedPhotoId],
  );

  const isSeedSynthetic = isSyntheticSeedPhotoHash(activePhoto?.sha256_raw);

  useEffect(() => {
    if (!activePhoto || isSeedSynthetic) {
      setLoadedImageUrl(null);
      setIsLoadingBlob(false);
      return;
    }

    const controller = new AbortController();
    let activeObjectUrl: string | null = null;
    setIsLoadingBlob(true);

    fetchEvidenceImageBlob(claimId, activePhoto.id, "webp", controller.signal)
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        activeObjectUrl = URL.createObjectURL(res.blob);
        setLoadedImageUrl(activeObjectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setLoadedImageUrl(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoadingBlob(false);
        }
      });

    return () => {
      controller.abort();
      if (activeObjectUrl) {
        URL.revokeObjectURL(activeObjectUrl);
      }
    };
  }, [claimId, activePhoto, isSeedSynthetic]);

  const visibleDetections = useMemo(() => {
    if (!activePhoto || allDetections.length === 0) {
      return [];
    }
    return allDetections.filter((d) => {
      if (d.foto_siniestro_id) {
        return d.foto_siniestro_id === activePhoto.id;
      }
      return photos.length === 1;
    });
  }, [allDetections, activePhoto, photos.length]);

  const laplacianDisplay = activePhoto
    ? parseDecimalDisplay(activePhoto.varianza_laplaciano, 0).toFixed(1)
    : "—";

  return (
    <section
      aria-labelledby="damage-canvas-heading"
      className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Camera className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <h2
            id="damage-canvas-heading"
            className="text-xs font-semibold uppercase tracking-wider text-slate-200"
          >
            Foto actual del siniestro ({formatDateAr(claimDateIso)})
          </h2>
        </div>

        <span className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-emerald-300">
          1024×1024 WebP · Lapl: {laplacianDisplay}
        </span>
      </div>

      {photos.length > 1 ? (
        <div className="flex flex-wrap gap-1.5">
          {photos.map((photo, idx) => {
            const count = detectionCountByPhotoId.get(photo.id) ?? 0;
            return (
              <button
                key={photo.id}
                type="button"
                onClick={() => setSelectedPhotoId(photo.id)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                  photo.id === activePhoto?.id
                    ? "border-sky-500/50 bg-sky-500/20 text-sky-200"
                    : "border-slate-700 bg-[#0b1120] text-slate-300 hover:border-slate-600"
                }`}
              >
                <span>
                  Foto {idx + 1}: {ANGLE_LABELS[photo.angulo]}
                </span>
                {count > 0 ? (
                  <span
                    className={`rounded-full px-1.5 py-0.2 text-[10px] font-bold tabular-nums ${
                      photo.id === activePhoto?.id
                        ? "bg-sky-400/25 text-sky-100"
                        : "bg-emerald-500/20 text-emerald-300"
                    }`}
                  >
                    {count}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="relative overflow-hidden rounded-xl border border-slate-800 bg-[#070c17]">
        <div className="relative mx-auto aspect-square w-full max-w-[380px]">
          {loadedImageUrl ? (
            <img
              src={loadedImageUrl}
              alt="Evidencia WebP 1024×1024 del siniestro"
              className="h-full w-full object-contain"
            />
          ) : (
            <svg
              viewBox="0 0 1000 1000"
              preserveAspectRatio="xMidYMid meet"
              className="h-full w-full"
              aria-label="Esquema técnico vehicular de referencia 1024×1024"
            >
              <defs>
                <radialGradient id="wf2-bg" cx="50%" cy="50%" r="70%">
                  <stop offset="0%" stopColor="#172554" stopOpacity="0.4" />
                  <stop offset="100%" stopColor="#050914" stopOpacity="1" />
                </radialGradient>
              </defs>
              <rect width="1000" height="1000" fill="url(#wf2-bg)" />
              <g stroke="rgba(51,65,85,0.28)" strokeWidth="1">
                {[200, 400, 600, 800].map((pos) => (
                  <g key={pos}>
                    <line x1={pos} y1="0" x2={pos} y2="1000" />
                    <line x1="0" y1={pos} x2="1000" y2={pos} />
                  </g>
                ))}
              </g>
              <ellipse cx="500" cy="760" rx="340" ry="38" fill="rgba(2,6,23,0.75)" />
              {/* Silueta vehicular estilo Wireframe 2 */}
              <path
                d="M150 675 L195 505 L350 455 L505 295 L745 295 L845 465 L875 675 Z"
                fill="rgba(71,85,105,0.42)"
                stroke="#94a3b8"
                strokeWidth="4"
              />
              <path
                d="M375 455 L515 320 L725 320 L795 455 Z"
                fill="rgba(15,23,42,0.72)"
                stroke="#38bdf8"
                strokeWidth="3"
              />
              <path
                d="M190 515 L250 495 L240 560 L185 560 Z"
                fill="rgba(56,189,248,0.45)"
                stroke="#7dd3fc"
                strokeWidth="2.5"
              />
              <circle cx="295" cy="685" r="78" fill="#0f172a" stroke="#94a3b8" strokeWidth="7" />
              <circle cx="295" cy="685" r="36" fill="#1e293b" stroke="#64748b" strokeWidth="3" />
              <circle cx="725" cy="685" r="78" fill="#0f172a" stroke="#94a3b8" strokeWidth="7" />
              <circle cx="725" cy="685" r="36" fill="#1e293b" stroke="#64748b" strokeWidth="3" />
              <circle
                cx="315"
                cy="605"
                r="24"
                fill="rgba(244,63,94,0.25)"
                stroke="#fb7185"
                strokeWidth="3"
                strokeDasharray="6 4"
              />
            </svg>
          )}

          {/* Overlay SVG interactivo de Bounding Boxes [ymin, xmin, ymax, xmax] */}
          <svg
            viewBox="0 0 1000 1000"
            preserveAspectRatio="none"
            className="pointer-events-auto absolute inset-0 h-full w-full"
            aria-label="Bounding boxes interactivos de daños detectados por IA"
          >
            {visibleDetections.map((det, index) => {
              if (det.bounding_box_normalized.length !== 4) {
                return null;
              }
              const [ymin, xmin, ymax, xmax] = det.bounding_box_normalized;
              const x = xmin * 1000;
              const y = ymin * 1000;
              const w = Math.max(20, (xmax - xmin) * 1000);
              const h = Math.max(20, (ymax - ymin) * 1000);
              const isSelected = selectedPieceCode === det.codigo_pieza;
              const palette = getBoxPalette(det, index, isSelected);
              const confPct = det.confianza_perceptual
                ? Math.round(parseDecimalDisplay(det.confianza_perceptual, 0) * 100)
                : null;
              const labelText = confPct
                ? `Box ${index + 1}: ${confPct}% Confianza`
                : `Box ${index + 1}: ${det.display_name}`;
              const pillWidth = Math.min(340, Math.max(245, labelText.length * 14.5));
              const pillX = Math.min(x, 1000 - pillWidth - 12);
              const labelY = y > 62 ? y - 48 : y + h + 10;

              return (
                <g
                  key={det.id}
                  tabIndex={0}
                  role="button"
                  aria-label={`Seleccionar ${det.display_name}`}
                  onClick={() =>
                    onSelectPiece(isSelected ? null : det.codigo_pieza)
                  }
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectPiece(isSelected ? null : det.codigo_pieza);
                    }
                  }}
                  className="cursor-pointer outline-none"
                >
                  <rect
                    x={x}
                    y={y}
                    width={w}
                    height={h}
                    rx={12}
                    fill={palette.fill}
                    stroke={palette.stroke}
                    strokeWidth={isSelected ? 8 : 5}
                  />
                  <rect
                    x={pillX}
                    y={labelY}
                    width={pillWidth}
                    height={38}
                    rx={10}
                    fill={palette.pillBg}
                  />
                  <text
                    x={pillX + 14}
                    y={labelY + 25}
                    fill={palette.pillText}
                    fontSize="21"
                    fontWeight="700"
                  >
                    {labelText}
                  </text>
                </g>
              );
            })}
          </svg>

          <span className="absolute right-2.5 top-2.5 rounded bg-slate-950/85 px-2 py-0.5 text-[10px] font-medium text-slate-300">
            {isLoadingBlob
              ? "Cargando evidencia…"
              : loadedImageUrl
                ? "Evidencia WebP Real"
                : "Esquema Técnico 1024×1024"}
          </span>
        </div>
      </div>

      {/* Lista de detecciones físicas VLM (Cero montos monetarios) */}
      <div className="space-y-2">
        {allDetections.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-700 bg-[#0b1120] p-3 text-xs text-slate-400">
            Este expediente aún no posee detecciones perceptuales VLM registradas. Ejecute el
            análisis de daños para visualizar los bounding boxes.
          </div>
        ) : visibleDetections.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-700 bg-[#0b1120] p-3 text-xs text-slate-400">
            Sin daños detectados en esta fotografía. Seleccione otra fotografía con detecciones
            para visualizar sus bounding boxes.
          </div>
        ) : (
          visibleDetections.map((det, idx) => {
            const isSelected = selectedPieceCode === det.codigo_pieza;
            const palette = getBoxPalette(det, idx, isSelected);
            return (
              <button
                key={det.id}
                type="button"
                onClick={() =>
                  onSelectPiece(isSelected ? null : det.codigo_pieza)
                }
                className={`w-full rounded-lg border p-3 text-left transition-colors ${
                  isSelected
                    ? "border-sky-400 bg-sky-950/35"
                    : "border-slate-800 bg-[#0b1120] hover:border-slate-700"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2 text-xs font-semibold text-white">
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: palette.stroke }}
                      aria-hidden="true"
                    />
                    <span>
                      PIEZA {idx + 1}: {det.display_name}
                    </span>
                  </span>

                  <span
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-bold ${
                      det.presente_en_inspeccion_previa
                        ? "border-amber-500/45 bg-amber-500/15 text-amber-300"
                        : det.requiere_reemplazo
                          ? "border-rose-500/45 bg-rose-500/15 text-rose-300"
                          : "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                    }`}
                  >
                    {formatActionPill(det)}
                  </span>
                </div>

                <p className="mt-1 text-xs text-slate-300">
                  Daño: {SEVERITY_LABELS[det.severidad_fisica]}
                  {det.notas_fisicas ? ` · ${det.notas_fisicas}` : ""}
                </p>

                {det.presente_en_inspeccion_previa ? (
                  <p className="mt-1 text-[11px] font-medium text-amber-300">
                    ⚠ Presente en fotos de alta de póliza (Preexistencia)
                  </p>
                ) : null}
              </button>
            );
          })
        )}
      </div>

      {activePhoto ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#0b1120] px-3 py-2 text-[11px] text-slate-400">
          <span className="flex items-center gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            <span className="font-mono">
              SHA-256: {activePhoto.sha256_raw.slice(0, 16)}…
            </span>
          </span>
          <span className="flex items-center gap-2 tabular-nums">
            <Eye className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
            <span>
              Brillo {parseDecimalDisplay(activePhoto.brillo_medio, 0).toFixed(1)} · ELA{" "}
              {activePhoto.ela_score ?? "—"} · PII rostros difuminados:{" "}
              {activePhoto.pii_rostros_difuminados}
            </span>
          </span>
        </div>
      ) : null}
    </section>
  );
}
