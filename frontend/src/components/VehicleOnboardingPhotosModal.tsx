import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  Camera,
  CheckCircle2,
  Loader2,
  Plus,
  Trash2,
  Upload,
  X,
} from "lucide-react";

import {
  ApiClientError,
  fetchOnboardingPhotoBlob,
  uploadVehicleOnboardingPhotos,
} from "../api/client";
import {
  ANGLE_LABELS,
  formatBytes,
  formatDateAr,
  isSyntheticSeedPhotoHash,
  PIECE_LABELS,
  type AnguloFoto,
  type OnboardingPhotoResponse,
  type PieceCode,
  type UserRole,
  type VehicleSummaryResponse,
} from "../types/domain";
import {
  compressAndValidateImage,
  type CompressedImageResult,
} from "../utils/imageCompressor";
import { ErrorAlert } from "./ErrorAlert";

interface VehicleOnboardingPhotosModalProps {
  vehicle: VehicleSummaryResponse | null;
  userRole: UserRole;
  onClose: () => void;
  onPhotosUpdated: (
    vehicleId: string,
    addedPhotos: OnboardingPhotoResponse[],
  ) => void;
}

interface PendingOnboardingUpload {
  id: string;
  angulo: AnguloFoto;
  compressed: CompressedImageResult;
}

const ONBOARDING_ANGLE_OPTIONS: AnguloFoto[] = [
  "FRONTAL",
  "TRASERA",
  "LATERAL_IZQ",
  "LATERAL_DER",
  "DETALLE_DANO",
  "TABLERO_KM",
];

const PIECE_OPTIONS = Object.keys(PIECE_LABELS) as PieceCode[];

function resolvePreexistingLabel(entry: Record<string, unknown>): string {
  const rawCode = entry.codigo_pieza ?? entry.piece_id;
  if (typeof rawCode === "string" && rawCode in PIECE_LABELS) {
    return PIECE_LABELS[rawCode as PieceCode];
  }
  if (typeof entry.descripcion === "string" && entry.descripcion) {
    return entry.descripcion;
  }
  return "Daño previo documentado";
}

function OnboardingPhotoPreviewCard({
  vehicleId,
  photo,
}: {
  vehicleId: string;
  photo: OnboardingPhotoResponse;
}) {
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const isSynthetic = isSyntheticSeedPhotoHash(photo.sha256_hash);

  useEffect(() => {
    if (isSynthetic) {
      setImageUrl(null);
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    let objectUrl: string | null = null;
    setIsLoading(true);

    fetchOnboardingPhotoBlob(vehicleId, photo.id, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        objectUrl = URL.createObjectURL(res.blob);
        setImageUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setImageUrl(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoading(false);
        }
      });

    return () => {
      controller.abort();
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [vehicleId, photo.id, isSynthetic]);

  return (
    <article className="overflow-hidden rounded-xl border border-slate-800 bg-[#0b1120]">
      <div className="relative aspect-square w-full bg-[#070c17]">
        {imageUrl ? (
          <img
            src={imageUrl}
            alt={`Inspección previa ${ANGLE_LABELS[photo.angulo]}`}
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 p-4 text-center">
            <Camera className="h-6 w-6 text-slate-500" aria-hidden="true" />
            <p className="text-[11px] font-medium text-slate-300">
              {isSynthetic
                ? "Registro de referencia (caso demo)"
                : isLoading
                  ? "Cargando imagen…"
                  : "Vista previa no disponible"}
            </p>
          </div>
        )}
        <span className="absolute left-2 top-2 rounded border border-slate-700 bg-slate-950/90 px-2 py-0.5 text-[10px] font-semibold text-slate-200">
          {ANGLE_LABELS[photo.angulo]}
        </span>
      </div>

      <div className="space-y-1.5 p-3 text-xs">
        <p className="text-[11px] text-slate-400">
          Tomada el {formatDateAr(photo.tomada_en)}
        </p>
        {photo.observaciones_alta ? (
          <p className="text-slate-200">{photo.observaciones_alta}</p>
        ) : (
          <p className="text-slate-400">Sin observaciones al alta.</p>
        )}
        {photo.danos_preexistentes_json.length > 0 ? (
          <div className="flex flex-wrap gap-1 pt-0.5">
            {photo.danos_preexistentes_json.map((entry, idx) => (
              <span
                key={idx}
                className="rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-200"
              >
                {resolvePreexistingLabel(entry)}
              </span>
            ))}
          </div>
        ) : null}
      </div>
    </article>
  );
}

export function VehicleOnboardingPhotosModal({
  vehicle,
  userRole,
  onClose,
  onPhotosUpdated,
}: VehicleOnboardingPhotosModalProps) {
  const titleId = useId();
  const baseId = useId();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const [selectedAngle, setSelectedAngle] = useState<AnguloFoto>("FRONTAL");
  const [observacionesAlta, setObservacionesAlta] = useState("");
  const [selectedPieces, setSelectedPieces] = useState<PieceCode[]>([]);
  const [pendingItems, setPendingItems] = useState<PendingOnboardingUpload[]>(
    [],
  );
  const [isProcessingImage, setIsProcessingImage] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<ApiClientError | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const canUpload =
    userRole === "PERITO_AUDITOR" || userRole === "GERENTE_ANTIFRAUDE";

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (vehicle && !dialog.open) {
      setSelectedAngle("FRONTAL");
      setObservacionesAlta("");
      setSelectedPieces([]);
      setPendingItems((prev) => {
        prev.forEach((item) => URL.revokeObjectURL(item.compressed.previewUrl));
        return [];
      });
      setLocalError(null);
      setServerError(null);
      setSuccessMessage(null);
      dialog.showModal();
    } else if (!vehicle && dialog.open) {
      dialog.close();
    }
  }, [vehicle]);

  useEffect(() => {
    return () => {
      controllerRef.current?.abort();
    };
  }, []);

  const clearPendingItems = () => {
    setPendingItems((prev) => {
      prev.forEach((item) => URL.revokeObjectURL(item.compressed.previewUrl));
      return [];
    });
  };

  const handleNativeClose = () => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setIsUploading(false);
    clearPendingItems();
    onClose();
  };

  const handleCloseClick = () => {
    dialogRef.current?.close();
  };

  const handleFileChange = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) {
      return;
    }
    setLocalError(null);
    setServerError(null);
    setSuccessMessage(null);
    setIsProcessingImage(true);

    try {
      const file = fileList[0];
      const compressed = await compressAndValidateImage(file);
      if (!compressed.edgePassed) {
        URL.revokeObjectURL(compressed.previewUrl);
        setLocalError(
          compressed.warnings[0] ??
            "La fotografía no supera el control mínimo de nitidez o iluminación. Tomala nuevamente con mejor luz.",
        );
        return;
      }

      const id =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random()}`;
      setPendingItems((prev) => [
        ...prev,
        { id, angulo: selectedAngle, compressed },
      ]);
    } catch (err) {
      setLocalError(
        err instanceof Error
          ? err.message
          : "No se pudo procesar la fotografía seleccionada.",
      );
    } finally {
      setIsProcessingImage(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  };

  const handleRemovePending = (id: string) => {
    setPendingItems((prev) => {
      const target = prev.find((item) => item.id === id);
      if (target) {
        URL.revokeObjectURL(target.compressed.previewUrl);
      }
      return prev.filter((item) => item.id !== id);
    });
  };

  const togglePreexistingPiece = (piece: PieceCode) => {
    setSelectedPieces((prev) =>
      prev.includes(piece)
        ? prev.filter((item) => item !== piece)
        : [...prev, piece],
    );
  };

  const handleUpload = async () => {
    if (!vehicle || pendingItems.length === 0) {
      return;
    }
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsUploading(true);
    setLocalError(null);
    setServerError(null);
    setSuccessMessage(null);

    try {
      const res = await uploadVehicleOnboardingPhotos(
        vehicle.id,
        pendingItems.map((item) => ({
          file: item.compressed.file,
          angulo: item.angulo,
        })),
        {
          observacionesAlta,
          danosPreexistentesPiezas: selectedPieces,
        },
        controller.signal,
      );
      if (controllerRef.current !== controller) {
        return;
      }
      clearPendingItems();
      setObservacionesAlta("");
      setSelectedPieces([]);
      setSuccessMessage(
        `Se incorporaron ${res.data.uploaded_count} fotografía(s) de inspección previa al legajo.`,
      );
      onPhotosUpdated(vehicle.id, res.data.fotos);
    } catch (err) {
      if (controllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          if (!err.isAborted) {
            setServerError(err);
          }
        } else {
          setServerError(
            new ApiClientError(
              "No se pudieron guardar las fotografías de inspección previa.",
              { code: "ONBOARDING_UPLOAD_ERROR" },
            ),
          );
        }
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsUploading(false);
        controllerRef.current = null;
      }
    }
  };

  const existingPhotos = useMemo(
    () => vehicle?.fotos_inspeccion_previa ?? [],
    [vehicle],
  );

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={(e) => {
        e.currentTarget.returnValue = "";
        handleNativeClose();
      }}
      className="w-full max-w-3xl"
    >
      <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-sky-500/35 bg-sky-500/10 text-sky-400">
            <Camera className="h-4 w-4" aria-hidden="true" />
          </div>
          <div>
            <h1 id={titleId} className="text-base font-semibold text-white">
              Inspección previa al alta de póliza
            </h1>
            <p className="text-xs text-slate-400">
              {vehicle
                ? `${vehicle.patente} · ${vehicle.vehiculo_descripcion} · Póliza ${vehicle.poliza.numero_poliza}`
                : "Legajo fotográfico de suscripción"}
            </p>
          </div>
        </div>

        <button
          type="button"
          autoFocus
          onClick={handleCloseClick}
          aria-label="Cerrar inspección previa"
          className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-900 text-slate-300 transition-colors hover:border-slate-600 hover:bg-slate-800 hover:text-white"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div className="space-y-5 p-5">
        {serverError ? (
          <ErrorAlert
            error={serverError}
            onDismiss={() => setServerError(null)}
          />
        ) : null}

        {successMessage ? (
          <div
            role="status"
            className="flex items-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-950/35 px-3.5 py-2.5 text-xs text-emerald-100"
          >
            <CheckCircle2
              className="h-4 w-4 shrink-0 text-emerald-400"
              aria-hidden="true"
            />
            <span>{successMessage}</span>
          </div>
        ) : null}

        <section className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Fotografías registradas ({existingPhotos.length})
            </h2>
          </div>

          {existingPhotos.length === 0 || !vehicle ? (
            <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-6 text-center text-xs text-slate-400">
              Este vehículo todavía no tiene fotografías de inspección previa
              registradas.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {existingPhotos.map((photo) => (
                <OnboardingPhotoPreviewCard
                  key={photo.id}
                  vehicleId={vehicle.id}
                  photo={photo}
                />
              ))}
            </div>
          )}
        </section>

        {canUpload && vehicle ? (
          <section className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-sky-300">
              Agregar nuevas fotos de suscripción
            </h2>

            {localError ? (
              <p
                role="alert"
                className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
              >
                {localError}
              </p>
            ) : null}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor={`${baseId}-angle`}
                  className="mb-1 block text-xs font-medium text-slate-200"
                >
                  Ángulo de la toma
                </label>
                <select
                  id={`${baseId}-angle`}
                  value={selectedAngle}
                  onChange={(e) => setSelectedAngle(e.target.value as AnguloFoto)}
                  className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-slate-100"
                >
                  {ONBOARDING_ANGLE_OPTIONS.map((ang) => (
                    <option key={ang} value={ang}>
                      {ANGLE_LABELS[ang]}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-end">
                <input
                  ref={fileInputRef}
                  id={`${baseId}-file`}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(e) => void handleFileChange(e.target.files)}
                  className="visually-hidden"
                />
                <label
                  htmlFor={`${baseId}-file`}
                  className="inline-flex min-h-9 w-full cursor-pointer items-center justify-center gap-2 rounded-lg border border-sky-500/45 bg-sky-500/15 px-3 py-2 text-xs font-semibold text-sky-200 transition-colors hover:bg-sky-500/25"
                >
                  {isProcessingImage ? (
                    <>
                      <Loader2
                        className="h-4 w-4 animate-spin"
                        aria-hidden="true"
                      />
                      <span>Optimizando imagen…</span>
                    </>
                  ) : (
                    <>
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      <span>Seleccionar foto</span>
                    </>
                  )}
                </label>
              </div>
            </div>

            {pendingItems.length > 0 ? (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {pendingItems.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-700 bg-[#111827] p-2 text-xs"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <img
                        src={item.compressed.previewUrl}
                        alt={ANGLE_LABELS[item.angulo]}
                        className="h-11 w-11 shrink-0 rounded object-cover"
                      />
                      <div className="min-w-0">
                        <p className="truncate font-semibold text-slate-100">
                          {ANGLE_LABELS[item.angulo]}
                        </p>
                        <p className="text-[11px] text-emerald-300">
                          {formatBytes(item.compressed.originalBytes)} →{" "}
                          {formatBytes(item.compressed.compressedBytes)}
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleRemovePending(item.id)}
                      aria-label={`Quitar foto ${ANGLE_LABELS[item.angulo]}`}
                      className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:border-rose-500/50 hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            ) : null}

            <div>
              <label
                htmlFor={`${baseId}-obs`}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Observaciones de inspección previa (opcional)
              </label>
              <input
                id={`${baseId}-obs`}
                type="text"
                maxLength={1000}
                value={observacionesAlta}
                onChange={(e) => setObservacionesAlta(e.target.value)}
                placeholder="Ej.: Rayón leve preexistente en paragolpes trasero."
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500"
              />
            </div>

            <div>
              <p className="mb-1.5 text-xs font-medium text-slate-200">
                Piezas con daño preexistente declarado (opcional)
              </p>
              <div className="flex flex-wrap gap-1.5">
                {PIECE_OPTIONS.map((piece) => {
                  const active = selectedPieces.includes(piece);
                  return (
                    <button
                      key={piece}
                      type="button"
                      aria-pressed={active}
                      onClick={() => togglePreexistingPiece(piece)}
                      className={`rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                        active
                          ? "border-amber-500/60 bg-amber-500/20 text-amber-200"
                          : "border-slate-700 bg-[#111827] text-slate-300 hover:border-slate-600"
                      }`}
                    >
                      {PIECE_LABELS[piece]}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex justify-end pt-1">
              <button
                type="button"
                disabled={pendingItems.length === 0 || isUploading}
                onClick={() => void handleUpload()}
                className="inline-flex min-h-9 items-center gap-2 rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isUploading ? (
                  <>
                    <Loader2
                      className="h-4 w-4 animate-spin"
                      aria-hidden="true"
                    />
                    <span>Guardando fotos…</span>
                  </>
                ) : (
                  <>
                    <Upload className="h-4 w-4" aria-hidden="true" />
                    <span>
                      Subir {pendingItems.length || ""} foto(s) al legajo
                    </span>
                  </>
                )}
              </button>
            </div>
          </section>
        ) : null}
      </div>
    </dialog>
  );
}
