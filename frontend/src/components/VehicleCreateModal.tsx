import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { Car, Camera, Loader2, Plus, Trash2, X } from "lucide-react";

import {
  ApiClientError,
  createVehicle,
  uploadVehicleOnboardingPhotos,
} from "../api/client";
import {
  ANGLE_LABELS,
  formatBytes,
  FRANQUICIA_TYPE_LABELS,
  OEM_SEGMENT_LABELS,
  PIECE_LABELS,
  type AnguloFoto,
  type FranquiciaTipo,
  type PieceCode,
  type VehicleOemSegment,
  type VehicleSummaryResponse,
} from "../types/domain";
import {
  compressAndValidateImage,
  type CompressedImageResult,
} from "../utils/imageCompressor";
import { ErrorAlert } from "./ErrorAlert";

interface VehicleCreateModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (vehicle: VehicleSummaryResponse) => void;
}

type FieldName =
  | "patente"
  | "vin"
  | "marca"
  | "modelo"
  | "anio"
  | "numeroPoliza"
  | "aseguradoNombre"
  | "sumaAsegurada"
  | "valorFranquicia";

type FormValues = {
  patente: string;
  vin: string;
  marca: string;
  modelo: string;
  version: string;
  anio: string;
  color: string;
  segmentoOem: VehicleOemSegment;
  numeroPoliza: string;
  aseguradoNombre: string;
  coberturaTipo: string;
  sumaAsegurada: string;
  tipoFranquicia: FranquiciaTipo;
  valorFranquicia: string;
};

type FieldErrors = Partial<Record<FieldName, string>>;

const PATENTE_RE = /^[A-Z0-9-]{5,24}$/;
const VIN_RE = /^[A-Z0-9]{8,32}$/;
const DECIMAL_RE = /^\d+(\.\d{1,2})?$/;

const SEGMENT_HINTS: Record<VehicleOemSegment, string> = {
  HATCHBACK: "Referencia gama compacta (ej. Peugeot 208, Yaris)",
  SEDAN: "Referencia gama mediana (ej. Cronos, Corolla)",
  PICKUP_SUV: "Referencia pickup / SUV (ej. Hilux, Ranger, SW4)",
};

const COBERTURA_OPTIONS = [
  {
    value: "TODO_RIESGO_CON_FRANQUICIA",
    label: "Todo Riesgo con Franquicia",
  },
  {
    value: "TERCEROS_COMPLETO",
    label: "Terceros Completo",
  },
  {
    value: "TODO_RIESGO_SIN_FRANQUICIA",
    label: "Todo Riesgo sin Franquicia",
  },
];

function buildInitialValues(): FormValues {
  const currentYear = Math.min(2100, Math.max(1950, new Date().getFullYear()));
  return {
    patente: "",
    vin: "",
    marca: "",
    modelo: "",
    version: "",
    anio: String(currentYear),
    color: "",
    segmentoOem: "HATCHBACK",
    numeroPoliza: "",
    aseguradoNombre: "",
    coberturaTipo: "TODO_RIESGO_CON_FRANQUICIA",
    sumaAsegurada: "15000000.00",
    tipoFranquicia: "FIJA",
    valorFranquicia: "120000.00",
  };
}

function normalizeDecimalInput(raw: string): string {
  return raw.trim().replace(",", ".");
}

function validateField(field: FieldName, values: FormValues): string | undefined {
  switch (field) {
    case "patente": {
      const v = values.patente.trim().toUpperCase();
      if (!v) return "Ingresá la patente del vehículo.";
      if (!PATENTE_RE.test(v)) {
        return "Usá entre 5 y 24 caracteres (letras, números o guiones).";
      }
      return undefined;
    }
    case "vin": {
      const v = values.vin.trim().toUpperCase();
      if (!v) return "Ingresá el número de chasis (VIN).";
      if (!VIN_RE.test(v)) {
        return "Debe tener entre 8 y 32 caracteres alfanuméricos sin espacios.";
      }
      return undefined;
    }
    case "marca": {
      if (values.marca.trim().length < 2) {
        return "Ingresá una marca de al menos 2 caracteres.";
      }
      return undefined;
    }
    case "modelo": {
      if (values.modelo.trim().length < 1) {
        return "Ingresá el modelo del vehículo.";
      }
      return undefined;
    }
    case "anio": {
      const raw = values.anio.trim();
      if (!/^\d{4}$/.test(raw)) {
        return "Ingresá un año válido de 4 dígitos (1950–2100).";
      }
      const year = Number(raw);
      if (year < 1950 || year > 2100) {
        return "El año debe estar entre 1950 y 2100.";
      }
      return undefined;
    }
    case "numeroPoliza": {
      if (values.numeroPoliza.trim().length < 3) {
        return "Ingresá un número de póliza (mín. 3 caracteres).";
      }
      return undefined;
    }
    case "aseguradoNombre": {
      if (values.aseguradoNombre.trim().length < 2) {
        return "Ingresá el nombre del titular o razón social.";
      }
      return undefined;
    }
    case "sumaAsegurada": {
      const cleaned = normalizeDecimalInput(values.sumaAsegurada);
      if (!DECIMAL_RE.test(cleaned) || Number(cleaned) <= 0) {
        return "Ingresá un importe mayor a 0 (hasta 2 decimales).";
      }
      return undefined;
    }
    case "valorFranquicia": {
      const cleaned = normalizeDecimalInput(values.valorFranquicia);
      if (!DECIMAL_RE.test(cleaned)) {
        return "Ingresá un valor numérico válido (hasta 2 decimales).";
      }
      if (
        (values.tipoFranquicia === "PORCENTUAL_SUMA" ||
          values.tipoFranquicia === "PORCENTUAL_DANO") &&
        Number(cleaned) > 100
      ) {
        return "El porcentaje de franquicia no puede superar 100.00%.";
      }
      return undefined;
    }
  }
}

const ORDERED_FIELDS: FieldName[] = [
  "patente",
  "vin",
  "marca",
  "modelo",
  "anio",
  "numeroPoliza",
  "aseguradoNombre",
  "sumaAsegurada",
  "valorFranquicia",
];

const ONBOARDING_ANGLES: AnguloFoto[] = [
  "FRONTAL",
  "TRASERA",
  "LATERAL_IZQ",
  "LATERAL_DER",
  "DETALLE_DANO",
  "TABLERO_KM",
];

const PIECE_OPTIONS = Object.keys(PIECE_LABELS) as PieceCode[];

interface PendingCreatePhoto {
  id: string;
  angulo: AnguloFoto;
  compressed: CompressedImageResult;
}

export function VehicleCreateModal({
  open,
  onClose,
  onCreated,
}: VehicleCreateModalProps) {
  const titleId = useId();
  const baseId = useId();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const fieldRefs = useRef<Partial<Record<FieldName, HTMLInputElement | null>>>(
    {},
  );

  const [values, setValues] = useState<FormValues>(buildInitialValues);
  const [touched, setTouched] = useState<Partial<Record<FieldName, boolean>>>(
    {},
  );
  const [errors, setErrors] = useState<FieldErrors>({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [serverError, setServerError] = useState<ApiClientError | null>(null);
  const [createdVehicle, setCreatedVehicle] =
    useState<VehicleSummaryResponse | null>(null);
  const [photoAngle, setPhotoAngle] = useState<AnguloFoto>("FRONTAL");
  const [pendingPhotos, setPendingPhotos] = useState<PendingCreatePhoto[]>([]);
  const [onboardingObs, setOnboardingObs] = useState("");
  const [preexistingPieces, setPreexistingPieces] = useState<PieceCode[]>([]);
  const [photoLocalError, setPhotoLocalError] = useState<string | null>(null);
  const [isProcessingPhoto, setIsProcessingPhoto] = useState(false);

  const clearPendingPhotos = () => {
    setPendingPhotos((prev) => {
      prev.forEach((item) => URL.revokeObjectURL(item.compressed.previewUrl));
      return [];
    });
  };

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setValues(buildInitialValues());
      setTouched({});
      setErrors({});
      setServerError(null);
      setCreatedVehicle(null);
      setPhotoAngle("FRONTAL");
      clearPendingPhotos();
      setOnboardingObs("");
      setPreexistingPieces([]);
      setPhotoLocalError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    return () => {
      controllerRef.current?.abort();
    };
  }, []);

  const handleNativeClose = () => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setIsSubmitting(false);
    clearPendingPhotos();
    onClose();
  };

  const handleOnboardingFileSelect = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) {
      return;
    }
    setPhotoLocalError(null);
    setIsProcessingPhoto(true);
    try {
      const compressed = await compressAndValidateImage(fileList[0]);
      if (!compressed.edgePassed) {
        URL.revokeObjectURL(compressed.previewUrl);
        setPhotoLocalError(
          compressed.warnings[0] ??
            "La foto no supera la validación mínima de nitidez o iluminación.",
        );
        return;
      }
      const id =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random()}`;
      setPendingPhotos((prev) => [
        ...prev,
        { id, angulo: photoAngle, compressed },
      ]);
    } catch (err) {
      setPhotoLocalError(
        err instanceof Error
          ? err.message
          : "No se pudo procesar la foto seleccionada.",
      );
    } finally {
      setIsProcessingPhoto(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  };

  const handleRemovePendingPhoto = (id: string) => {
    setPendingPhotos((prev) => {
      const target = prev.find((item) => item.id === id);
      if (target) {
        URL.revokeObjectURL(target.compressed.previewUrl);
      }
      return prev.filter((item) => item.id !== id);
    });
  };

  const togglePreexistingPiece = (piece: PieceCode) => {
    setPreexistingPieces((prev) =>
      prev.includes(piece)
        ? prev.filter((item) => item !== piece)
        : [...prev, piece],
    );
  };

  const handleCancelClick = () => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setIsSubmitting(false);
    dialogRef.current?.close();
  };

  const updateField = (field: keyof FormValues, nextValue: string) => {
    setValues((prev) => {
      const updated = { ...prev, [field]: nextValue };
      if (field in touched || field in errors) {
        const maybeField = field as FieldName;
        if (ORDERED_FIELDS.includes(maybeField)) {
          const nextError = validateField(maybeField, updated);
          setErrors((curr) => {
            if (!nextError && curr[maybeField]) {
              const copy = { ...curr };
              delete copy[maybeField];
              return copy;
            }
            if (curr[maybeField]) {
              return { ...curr, [maybeField]: nextError };
            }
            return curr;
          });
        }
      }
      if (field === "tipoFranquicia") {
        const nextFranqError = validateField("valorFranquicia", updated);
        setErrors((curr) => {
          if (!nextFranqError && curr.valorFranquicia) {
            const copy = { ...curr };
            delete copy.valorFranquicia;
            return copy;
          }
          if (touched.valorFranquicia && nextFranqError) {
            return { ...curr, valorFranquicia: nextFranqError };
          }
          return curr;
        });
      }
      return updated;
    });
  };

  const handleBlur = (field: FieldName) => {
    setTouched((prev) => ({ ...prev, [field]: true }));
    const err = validateField(field, values);
    setErrors((prev) => {
      if (!err) {
        if (!prev[field]) return prev;
        const copy = { ...prev };
        delete copy[field];
        return copy;
      }
      return { ...prev, [field]: err };
    });
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setServerError(null);

    const nextErrors: FieldErrors = {};
    const allTouched: Partial<Record<FieldName, boolean>> = {};
    let firstInvalid: FieldName | null = null;

    for (const field of ORDERED_FIELDS) {
      allTouched[field] = true;
      const err = validateField(field, values);
      if (err) {
        nextErrors[field] = err;
        if (!firstInvalid) {
          firstInvalid = field;
        }
      }
    }

    setTouched(allTouched);
    setErrors(nextErrors);

    if (firstInvalid) {
      fieldRefs.current[firstInvalid]?.focus();
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setIsSubmitting(true);

    try {
      let baseVehicle = createdVehicle;
      if (!baseVehicle) {
        const response = await createVehicle(
          {
            patente: values.patente.trim().toUpperCase(),
            vin: values.vin.trim().toUpperCase(),
            marca: values.marca.trim(),
            modelo: values.modelo.trim(),
            version: values.version.trim() || null,
            anio: Number(values.anio.trim()),
            color: values.color.trim() || null,
            segmento_oem: values.segmentoOem,
            poliza: {
              numero_poliza: values.numeroPoliza.trim().toUpperCase(),
              asegurado_nombre: values.aseguradoNombre.trim(),
              cobertura_tipo: values.coberturaTipo,
              suma_asegurada: normalizeDecimalInput(values.sumaAsegurada),
              tipo_franquicia: values.tipoFranquicia,
              valor_franquicia: normalizeDecimalInput(values.valorFranquicia),
            },
          },
          controller.signal,
        );
        baseVehicle = response.data;
        if (controllerRef.current === controller) {
          setCreatedVehicle(baseVehicle);
        }
      }

      if (pendingPhotos.length > 0) {
        const uploadRes = await uploadVehicleOnboardingPhotos(
          baseVehicle.id,
          pendingPhotos.map((item) => ({
            file: item.compressed.file,
            angulo: item.angulo,
          })),
          {
            observacionesAlta: onboardingObs,
            danosPreexistentesPiezas: preexistingPieces,
          },
          controller.signal,
        );
        baseVehicle = {
          ...baseVehicle,
          onboarding_photos_count:
            baseVehicle.onboarding_photos_count + uploadRes.data.uploaded_count,
          fotos_inspeccion_previa: [
            ...baseVehicle.fotos_inspeccion_previa,
            ...uploadRes.data.fotos,
          ],
        };
      }

      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setIsSubmitting(false);
        onCreated(baseVehicle);
        dialogRef.current?.close();
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setIsSubmitting(false);
        if (createdVehicle) {
          onCreated(createdVehicle);
        }
        if (err instanceof ApiClientError) {
          if (!err.isAborted) {
            setServerError(err);
          }
        } else {
          setServerError(
            new ApiClientError(
              "No se pudo registrar el vehículo. Intentá nuevamente.",
              { code: "VEHICLE_CREATE_ERROR" },
            ),
          );
        }
      }
    }
  };

  const isPercentFranquicia =
    values.tipoFranquicia === "PORCENTUAL_SUMA" ||
    values.tipoFranquicia === "PORCENTUAL_DANO";

  const fieldId = (name: string) => `${baseId}-${name}`;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={handleNativeClose}
      className="w-full max-w-2xl"
    >
      <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-sky-500/35 bg-sky-500/10 text-sky-400">
            <Car className="h-4 w-4" aria-hidden="true" />
          </div>
          <div>
            <h1 id={titleId} className="text-base font-semibold text-white">
              Registrar nuevo vehículo y póliza
            </h1>
            <p className="text-xs text-slate-400">
              Alta de unidad asegurada con catálogo OEM automático por segmento.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleCancelClick}
          aria-label="Cerrar diálogo"
          className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-900 text-slate-300 transition-colors hover:border-slate-600 hover:bg-slate-800 hover:text-white"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <form
        method="post"
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-5 p-5"
      >
        {serverError ? (
          <ErrorAlert
            error={serverError}
            onDismiss={() => setServerError(null)}
          />
        ) : null}

        <fieldset className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <legend className="px-1.5 text-xs font-semibold uppercase tracking-wider text-sky-300">
            Datos del vehículo
          </legend>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor={fieldId("patente")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Patente <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.patente = el;
                }}
                id={fieldId("patente")}
                name="patente"
                type="text"
                autoFocus
                required
                minLength={5}
                maxLength={24}
                autoCapitalize="characters"
                autoCorrect="off"
                spellCheck={false}
                enterKeyHint="next"
                value={values.patente}
                onChange={(e) =>
                  updateField("patente", e.target.value.toUpperCase())
                }
                onBlur={() => handleBlur("patente")}
                aria-invalid={errors.patente ? "true" : undefined}
                aria-describedby={`${fieldId("patente")}-help${
                  errors.patente ? ` ${fieldId("patente")}-err` : ""
                }`}
                placeholder="AF-324-KP"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 font-mono text-sm uppercase text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              <p
                id={`${fieldId("patente")}-help`}
                className="mt-1 text-[11px] text-slate-400"
              >
                Ej: AF-324-KP o AG123BC
              </p>
              {errors.patente ? (
                <p
                  id={`${fieldId("patente")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.patente}
                </p>
              ) : null}
            </div>

            <div>
              <label
                htmlFor={fieldId("vin")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                VIN (Chasis){" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.vin = el;
                }}
                id={fieldId("vin")}
                name="vin"
                type="text"
                required
                minLength={8}
                maxLength={32}
                autoCapitalize="characters"
                autoCorrect="off"
                spellCheck={false}
                enterKeyHint="next"
                value={values.vin}
                onChange={(e) =>
                  updateField("vin", e.target.value.toUpperCase())
                }
                onBlur={() => handleBlur("vin")}
                aria-invalid={errors.vin ? "true" : undefined}
                aria-describedby={`${fieldId("vin")}-help${
                  errors.vin ? ` ${fieldId("vin")}-err` : ""
                }`}
                placeholder="8AD2C5F29PG088412"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 font-mono text-sm uppercase text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              <p
                id={`${fieldId("vin")}-help`}
                className="mt-1 text-[11px] text-slate-400"
              >
                Mínimo 8 caracteres alfanuméricos; los primeros 8 definen el
                catálogo OEM.
              </p>
              {errors.vin ? (
                <p
                  id={`${fieldId("vin")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.vin}
                </p>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label
                htmlFor={fieldId("marca")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Marca <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.marca = el;
                }}
                id={fieldId("marca")}
                name="marca"
                type="text"
                required
                minLength={2}
                maxLength={64}
                enterKeyHint="next"
                value={values.marca}
                onChange={(e) => updateField("marca", e.target.value)}
                onBlur={() => handleBlur("marca")}
                aria-invalid={errors.marca ? "true" : undefined}
                aria-describedby={
                  errors.marca ? `${fieldId("marca")}-err` : undefined
                }
                placeholder="Toyota"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.marca ? (
                <p
                  id={`${fieldId("marca")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.marca}
                </p>
              ) : null}
            </div>

            <div>
              <label
                htmlFor={fieldId("modelo")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Modelo <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.modelo = el;
                }}
                id={fieldId("modelo")}
                name="modelo"
                type="text"
                required
                minLength={1}
                maxLength={80}
                enterKeyHint="next"
                value={values.modelo}
                onChange={(e) => updateField("modelo", e.target.value)}
                onBlur={() => handleBlur("modelo")}
                aria-invalid={errors.modelo ? "true" : undefined}
                aria-describedby={
                  errors.modelo ? `${fieldId("modelo")}-err` : undefined
                }
                placeholder="Corolla"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.modelo ? (
                <p
                  id={`${fieldId("modelo")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.modelo}
                </p>
              ) : null}
            </div>

            <div>
              <label
                htmlFor={fieldId("anio")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Año <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.anio = el;
                }}
                id={fieldId("anio")}
                name="anio"
                type="text"
                inputMode="numeric"
                required
                maxLength={4}
                enterKeyHint="next"
                value={values.anio}
                onChange={(e) => updateField("anio", e.target.value)}
                onBlur={() => handleBlur("anio")}
                aria-invalid={errors.anio ? "true" : undefined}
                aria-describedby={
                  errors.anio ? `${fieldId("anio")}-err` : undefined
                }
                placeholder="2024"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 font-mono text-sm text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.anio ? (
                <p
                  id={`${fieldId("anio")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.anio}
                </p>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor={fieldId("version")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Versión (opcional)
              </label>
              <input
                id={fieldId("version")}
                name="version"
                type="text"
                maxLength={80}
                enterKeyHint="next"
                value={values.version}
                onChange={(e) => updateField("version", e.target.value)}
                placeholder="SEG Hybrid eCVT"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
              />
            </div>

            <div>
              <label
                htmlFor={fieldId("color")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Color (opcional)
              </label>
              <input
                id={fieldId("color")}
                name="color"
                type="text"
                maxLength={48}
                enterKeyHint="next"
                value={values.color}
                onChange={(e) => updateField("color", e.target.value)}
                placeholder="Gris Plata"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
              />
            </div>
          </div>

          <fieldset className="space-y-2 rounded-lg border border-slate-800 bg-[#111827] p-3">
            <legend className="px-1 text-xs font-medium text-slate-200">
              Segmento tarifario OEM{" "}
              <span aria-hidden="true" className="text-rose-400">*</span>
            </legend>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(Object.keys(OEM_SEGMENT_LABELS) as VehicleOemSegment[]).map(
                (seg) => {
                  const id = fieldId(`seg-${seg}`);
                  return (
                    <label
                      key={seg}
                      htmlFor={id}
                      className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs transition-colors ${
                        values.segmentoOem === seg
                          ? "border-sky-500/60 bg-sky-500/10 text-white"
                          : "border-slate-700 bg-[#0b1120] text-slate-300 hover:border-slate-600"
                      }`}
                    >
                      <input
                        id={id}
                        type="radio"
                        name="segmento_oem"
                        value={seg}
                        checked={values.segmentoOem === seg}
                        onChange={() => updateField("segmentoOem", seg)}
                        className="mt-0.5 shrink-0"
                      />
                      <span>
                        <span className="block font-semibold">
                          {OEM_SEGMENT_LABELS[seg]}
                        </span>
                        <span className="mt-0.5 block text-[11px] text-slate-400">
                          {SEGMENT_HINTS[seg]}
                        </span>
                      </span>
                    </label>
                  );
                },
              )}
            </div>
          </fieldset>
        </fieldset>

        <fieldset className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <legend className="px-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-300">
            Póliza vigente
          </legend>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor={fieldId("numeroPoliza")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                N° de póliza{" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.numeroPoliza = el;
                }}
                id={fieldId("numeroPoliza")}
                name="numero_poliza"
                type="text"
                required
                minLength={3}
                maxLength={64}
                autoCapitalize="characters"
                autoCorrect="off"
                spellCheck={false}
                enterKeyHint="next"
                value={values.numeroPoliza}
                onChange={(e) =>
                  updateField("numeroPoliza", e.target.value.toUpperCase())
                }
                onBlur={() => handleBlur("numeroPoliza")}
                aria-invalid={errors.numeroPoliza ? "true" : undefined}
                aria-describedby={
                  errors.numeroPoliza
                    ? `${fieldId("numeroPoliza")}-err`
                    : undefined
                }
                placeholder="04-9821045"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 font-mono text-sm uppercase text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.numeroPoliza ? (
                <p
                  id={`${fieldId("numeroPoliza")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.numeroPoliza}
                </p>
              ) : null}
            </div>

            <div>
              <label
                htmlFor={fieldId("aseguradoNombre")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Titular / Asegurado{" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.aseguradoNombre = el;
                }}
                id={fieldId("aseguradoNombre")}
                name="asegurado_nombre"
                type="text"
                required
                minLength={2}
                maxLength={160}
                autoComplete="name"
                enterKeyHint="next"
                value={values.aseguradoNombre}
                onChange={(e) => updateField("aseguradoNombre", e.target.value)}
                onBlur={() => handleBlur("aseguradoNombre")}
                aria-invalid={errors.aseguradoNombre ? "true" : undefined}
                aria-describedby={
                  errors.aseguradoNombre
                    ? `${fieldId("aseguradoNombre")}-err`
                    : undefined
                }
                placeholder="María Laura Gómez"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.aseguradoNombre ? (
                <p
                  id={`${fieldId("aseguradoNombre")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.aseguradoNombre}
                </p>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor={fieldId("coberturaTipo")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Cobertura{" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <select
                id={fieldId("coberturaTipo")}
                name="cobertura_tipo"
                value={values.coberturaTipo}
                onChange={(e) => updateField("coberturaTipo", e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-sm text-slate-100"
              >
                {COBERTURA_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor={fieldId("sumaAsegurada")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Suma asegurada (ARS){" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.sumaAsegurada = el;
                }}
                id={fieldId("sumaAsegurada")}
                name="suma_asegurada"
                type="text"
                inputMode="decimal"
                required
                enterKeyHint="next"
                value={values.sumaAsegurada}
                onChange={(e) => updateField("sumaAsegurada", e.target.value)}
                onBlur={() => handleBlur("sumaAsegurada")}
                aria-invalid={errors.sumaAsegurada ? "true" : undefined}
                aria-describedby={
                  errors.sumaAsegurada
                    ? `${fieldId("sumaAsegurada")}-err`
                    : undefined
                }
                placeholder="15000000.00"
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 font-mono text-sm text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.sumaAsegurada ? (
                <p
                  id={`${fieldId("sumaAsegurada")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.sumaAsegurada}
                </p>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
            <fieldset className="space-y-2 rounded-lg border border-slate-800 bg-[#111827] p-3 sm:col-span-7">
              <legend className="px-1 text-xs font-medium text-slate-200">
                Tipo de franquicia{" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </legend>
              <div className="flex flex-wrap gap-3">
                {(Object.keys(FRANQUICIA_TYPE_LABELS) as FranquiciaTipo[]).map(
                  (tipo) => {
                    const id = fieldId(`franq-${tipo}`);
                    return (
                      <label
                        key={tipo}
                        htmlFor={id}
                        className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-200"
                      >
                        <input
                          id={id}
                          type="radio"
                          name="tipo_franquicia"
                          value={tipo}
                          checked={values.tipoFranquicia === tipo}
                          onChange={() => updateField("tipoFranquicia", tipo)}
                        />
                        <span>{FRANQUICIA_TYPE_LABELS[tipo]}</span>
                      </label>
                    );
                  },
                )}
              </div>
            </fieldset>

            <div className="sm:col-span-5">
              <label
                htmlFor={fieldId("valorFranquicia")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                {isPercentFranquicia
                  ? "Porcentaje franquicia (%)"
                  : "Valor franquicia (ARS)"}{" "}
                <span aria-hidden="true" className="text-rose-400">*</span>
              </label>
              <input
                ref={(el) => {
                  fieldRefs.current.valorFranquicia = el;
                }}
                id={fieldId("valorFranquicia")}
                name="valor_franquicia"
                type="text"
                inputMode="decimal"
                required
                enterKeyHint="done"
                value={values.valorFranquicia}
                onChange={(e) => updateField("valorFranquicia", e.target.value)}
                onBlur={() => handleBlur("valorFranquicia")}
                aria-invalid={errors.valorFranquicia ? "true" : undefined}
                aria-describedby={
                  errors.valorFranquicia
                    ? `${fieldId("valorFranquicia")}-err`
                    : undefined
                }
                placeholder={isPercentFranquicia ? "2.00" : "120000.00"}
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 font-mono text-sm text-slate-100 placeholder:text-slate-500 aria-[invalid=true]:border-rose-500"
              />
              {errors.valorFranquicia ? (
                <p
                  id={`${fieldId("valorFranquicia")}-err`}
                  role="alert"
                  className="mt-1 text-xs text-rose-300"
                >
                  {errors.valorFranquicia}
                </p>
              ) : null}
            </div>
          </div>
        </fieldset>

        <fieldset className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <legend className="px-1.5 text-xs font-semibold uppercase tracking-wider text-sky-300">
            Inspección previa (fotos de alta de póliza · opcional)
          </legend>

          {createdVehicle ? (
            <p className="rounded-lg border border-amber-500/40 bg-amber-950/35 px-3 py-2 text-xs text-amber-100">
              El vehículo <strong>{createdVehicle.patente}</strong> ya quedó
              registrado. Podés reintentar la carga de fotos previas o cerrar.
            </p>
          ) : null}

          {photoLocalError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {photoLocalError}
            </p>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor={fieldId("onbAngle")}
                className="mb-1 block text-xs font-medium text-slate-200"
              >
                Ángulo de inspección
              </label>
              <select
                id={fieldId("onbAngle")}
                value={photoAngle}
                onChange={(e) => setPhotoAngle(e.target.value as AnguloFoto)}
                className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-slate-100"
              >
                {ONBOARDING_ANGLES.map((ang) => (
                  <option key={ang} value={ang}>
                    {ANGLE_LABELS[ang]}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-end">
              <input
                ref={fileInputRef}
                id={fieldId("onbFile")}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={(e) => void handleOnboardingFileSelect(e.target.files)}
                className="visually-hidden"
              />
              <label
                htmlFor={fieldId("onbFile")}
                className="inline-flex min-h-9 w-full cursor-pointer items-center justify-center gap-2 rounded-lg border border-sky-500/45 bg-sky-500/15 px-3 py-2 text-xs font-semibold text-sky-200 transition-colors hover:bg-sky-500/25"
              >
                {isProcessingPhoto ? (
                  <>
                    <Loader2
                      className="h-4 w-4 animate-spin"
                      aria-hidden="true"
                    />
                    <span>Procesando…</span>
                  </>
                ) : (
                  <>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>Adjuntar foto previa</span>
                  </>
                )}
              </label>
            </div>
          </div>

          {pendingPhotos.length > 0 ? (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {pendingPhotos.map((item) => (
                <div
                  key={item.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-700 bg-[#111827] p-2 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <img
                      src={item.compressed.previewUrl}
                      alt={ANGLE_LABELS[item.angulo]}
                      className="h-10 w-10 shrink-0 rounded object-cover"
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
                    onClick={() => handleRemovePendingPhoto(item.id)}
                    aria-label={`Quitar foto ${ANGLE_LABELS[item.angulo]}`}
                    className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:text-rose-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <p className="flex items-center gap-1.5 text-[11px] text-slate-400">
              <Camera className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>
                Podés adjuntar fotos ahora o cargarlas luego desde el padrón.
              </span>
            </p>
          )}

          {pendingPhotos.length > 0 ? (
            <div className="space-y-2.5 pt-1">
              <div>
                <label
                  htmlFor={fieldId("onbObs")}
                  className="mb-1 block text-xs font-medium text-slate-200"
                >
                  Observaciones de suscripción (opcional)
                </label>
                <input
                  id={fieldId("onbObs")}
                  type="text"
                  maxLength={1000}
                  value={onboardingObs}
                  onChange={(e) => setOnboardingObs(e.target.value)}
                  placeholder="Ej.: Sin daños previos o detalle de abolladura leve."
                  className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500"
                />
              </div>

              <div>
                <p className="mb-1.5 text-xs font-medium text-slate-200">
                  Piezas con daño preexistente (opcional)
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {PIECE_OPTIONS.map((piece) => {
                    const active = preexistingPieces.includes(piece);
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
            </div>
          ) : null}
        </fieldset>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-800 pt-4">
          <button
            type="button"
            onClick={handleCancelClick}
            className="inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 px-4 text-xs font-medium text-slate-200 transition-colors hover:bg-slate-700"
          >
            Cancelar
          </button>
          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-sky-500 px-4 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                <span>Registrando…</span>
              </>
            ) : (
              <span>Guardar vehículo y póliza</span>
            )}
          </button>
        </div>
      </form>
    </dialog>
  );
}
