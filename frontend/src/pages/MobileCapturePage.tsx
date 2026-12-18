import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Cpu,
  FileCheck2,
  FileUp,
  Plus,
  RotateCcw,
  Send,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";

import {
  analyzeClaimDamage,
  ApiClientError,
  createClaim,
  listClaims,
  listVehicles,
  listWorkshops,
  parseBudgetDocument,
  uploadEvidencePack,
} from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import {
  CAPTURE_STEPS,
  GuidedCamera,
  type CapturedPhotoMap,
} from "../components/GuidedCamera";
import { VehicleCreateModal } from "../components/VehicleCreateModal";
import { useAuth } from "../context/AuthContext";
import {
  ACTION_LABELS,
  ANGLE_LABELS,
  formatArs,
  formatBytes,
  PIECE_LABELS,
  type AnguloFoto,
  type BudgetItemCreateRequest,
  type ClaimSummaryResponse,
  type EvidenceUploadPackResponse,
  type ParsedBudgetDraftResponse,
  type PieceCode,
  type TechnicalAction,
  type UserRole,
  type VehicleSummaryResponse,
  type VisionDamageAssessmentResponse,
  type WorkshopOptionResponse,
} from "../types/domain";
import type { CompressedImageResult } from "../utils/imageCompressor";

interface MobileCapturePageProps {
  userRole: UserRole;
  initialClaimId: string | null;
  initialPatente?: string | null;
  onOpenConsole: (claimId: string) => void;
  onBackToInbox: () => void;
}

const PIECE_OPTIONS = Object.keys(PIECE_LABELS) as PieceCode[];
const ACTION_OPTIONS: TechnicalAction[] = [
  "REPARAR_Y_PINTAR",
  "REEMPLAZAR",
  "PULIR_Y_ABRILLANTAR",
];

function toCents(raw: string): number {
  const trimmed = raw.trim().replace(/\$/g, "").replace(/\s+/g, "");
  if (!trimmed) {
    return 0;
  }
  let normalized = trimmed;
  if (normalized.includes(",") && normalized.includes(".")) {
    normalized =
      normalized.lastIndexOf(",") > normalized.lastIndexOf(".")
        ? normalized.replace(/\./g, "").replace(",", ".")
        : normalized.replace(/,/g, "");
  } else if (normalized.includes(",")) {
    normalized = /^\d{1,3}(?:,\d{3})+$/.test(normalized)
      ? normalized.replace(/,/g, "")
      : normalized.replace(",", ".");
  } else if (/^\d{1,3}(?:\.\d{3})+$/.test(normalized)) {
    normalized = normalized.replace(/\./g, "");
  }
  if (!/^\d+(?:\.\d+)?$/.test(normalized)) {
    return 0;
  }
  const [intPart, fracPart = ""] = normalized.split(".");
  return Number(intPart) * 100 + Number(`${fracPart}00`.slice(0, 2));
}

function centsToDecimalString(cents: number): string {
  const safe = Math.max(0, Math.round(cents));
  const intPart = Math.floor(safe / 100);
  const fracPart = String(safe % 100).padStart(2, "0");
  return `${intPart}.${fracPart}`;
}

function normalizeDecimalInput(raw: string): string {
  return centsToDecimalString(toCents(raw));
}

function defaultOccurrenceLocal(): string {
  const d = new Date(Date.now() - 3600 * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours(),
  )}:${pad(d.getMinutes())}`;
}

export function MobileCapturePage({
  userRole,
  initialClaimId,
  initialPatente = null,
  onOpenConsole,
  onBackToInbox,
}: MobileCapturePageProps) {
  const { user } = useAuth();
  const [wizardStep, setWizardStep] = useState<1 | 2 | 3>(
    initialClaimId ? 2 : 1,
  );
  const [claims, setClaims] = useState<ClaimSummaryResponse[]>([]);
  const [vehicles, setVehicles] = useState<VehicleSummaryResponse[]>([]);
  const [workshops, setWorkshops] = useState<WorkshopOptionResponse[]>([]);
  const [isLoadingVehicles, setIsLoadingVehicles] = useState(true);
  const [vehiclesError, setVehiclesError] = useState<string | null>(null);
  const [vehicleCreateOpen, setVehicleCreateOpen] = useState(false);
  const [vehicleNotice, setVehicleNotice] = useState<string | null>(null);
  const [mode, setMode] = useState<"existing" | "new">(
    initialClaimId ? "existing" : "new",
  );
  const [selectedClaimId, setSelectedClaimId] = useState<string>(
    initialClaimId ?? "",
  );
  const [patente, setPatente] = useState(initialPatente ?? "");
  const [fechaOcurrencia, setFechaOcurrencia] = useState(defaultOccurrenceLocal);
  const [relatoDenuncia, setRelatoDenuncia] = useState(
    "Roce lateral delantero izquierdo durante maniobra en estacionamiento.",
  );

  const [includeBudget, setIncludeBudget] = useState(true);
  const [budgetSectionOpen, setBudgetSectionOpen] = useState(true);
  const [tallerNombre, setTallerNombre] = useState("Taller Homologado Central");
  const [tallerCuit, setTallerCuit] = useState<string | null>(null);
  const [observacionesTaller, setObservacionesTaller] = useState<string | null>(
    null,
  );
  const [numeroPresupuesto, setNumeroPresupuesto] = useState("PRE-2026-901");
  const [budgetItems, setBudgetItems] = useState<BudgetItemCreateRequest[]>([
    {
      codigo_pieza: "PIEZA_GUARDABARROS_DEL_IZQ",
      descripcion_taller: "Reparación y pintura guardabarros delantero izquierdo",
      accion_cotizada: "REPARAR_Y_PINTAR",
      horas_chapa_cotizadas: "4.00",
      panos_pintura_cotizados: "1.00",
      costo_repuesto_cotizado: "0.00",
      costo_mano_obra_cotizado: "250000.00",
      subtotal_item_cotizado: "250000.00",
    },
  ]);

  const [capturedByAngle, setCapturedByAngle] = useState<CapturedPhotoMap>({});
  const [allowBypassEdgeBlock, setAllowBypassEdgeBlock] = useState(false);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [uploadResult, setUploadResult] =
    useState<EvidenceUploadPackResponse | null>(null);
  const [aiResult, setAiResult] =
    useState<VisionDamageAssessmentResponse | null>(null);
  const [createdClaimNumber, setCreatedClaimNumber] = useState<string | null>(
    null,
  );
  const [ocrDraft, setOcrDraft] = useState<ParsedBudgetDraftResponse | null>(
    null,
  );
  const [isParsingOcr, setIsParsingOcr] = useState(false);
  const [ocrError, setOcrError] = useState<string | null>(null);
  const [ocrNotice, setOcrNotice] = useState<string | null>(null);

  const requestControllerRef = useRef<AbortController | null>(null);
  const ocrControllerRef = useRef<AbortController | null>(null);
  const ocrFileInputRef = useRef<HTMLInputElement | null>(null);
  const capturedUrlsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const controller = new AbortController();
    listClaims({ signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        setClaims(res.data.items);
        if (!initialClaimId && res.data.items.length > 0) {
          setSelectedClaimId((prev) => prev || res.data.items[0].id);
        }
      })
      .catch(() => {
        // Permite reintentar o usar modo creación
      });

    setIsLoadingVehicles(true);
    setVehiclesError(null);
    listVehicles({ onlyVigente: true, signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        const loaded = res.data.items;
        setVehicles(loaded);
        if (loaded.length > 0) {
          setPatente((prev) => {
            if (
              initialPatente &&
              loaded.some((v) => v.patente === initialPatente)
            ) {
              return initialPatente;
            }
            if (prev && loaded.some((v) => v.patente === prev)) {
              return prev;
            }
            return loaded[0].patente;
          });
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) {
          return;
        }
        setVehiclesError(
          err instanceof ApiClientError
            ? err.message
            : "No se pudo cargar la lista de vehículos asegurados.",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoadingVehicles(false);
        }
      });

    listWorkshops(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        const loadedWorkshops = res.data.items;
        setWorkshops(loadedWorkshops);
        if (loadedWorkshops.length > 0) {
          setTallerNombre((prev) => {
            if (userRole === "TALLER" && user) {
              const own = loadedWorkshops.find(
                (w) =>
                  w.id === user.id ||
                  (user.taller_codigo && w.taller_codigo === user.taller_codigo),
              );
              if (own) {
                return own.nombre_completo;
              }
            }
            if (
              prev &&
              prev !== "Taller Homologado Central" &&
              loadedWorkshops.some((w) => w.nombre_completo === prev)
            ) {
              return prev;
            }
            return loadedWorkshops[0].nombre_completo;
          });
        }
      })
      .catch(() => {
        // Mantiene valor de respaldo si falla la carga de talleres
      });

    return () => {
      controller.abort();
    };
  }, [initialClaimId, initialPatente, user, userRole]);

  useEffect(() => {
    const urls = capturedUrlsRef.current;
    return () => {
      requestControllerRef.current?.abort();
      ocrControllerRef.current?.abort();
      for (const url of urls) {
        URL.revokeObjectURL(url);
      }
      urls.clear();
    };
  }, []);

  const handleCapturePhoto = useCallback(
    (angulo: AnguloFoto, result: CompressedImageResult) => {
      setCapturedByAngle((prev) => {
        const previous = prev[angulo];
        if (previous?.previewUrl) {
          URL.revokeObjectURL(previous.previewUrl);
          capturedUrlsRef.current.delete(previous.previewUrl);
        }
        capturedUrlsRef.current.add(result.previewUrl);
        return { ...prev, [angulo]: result };
      });
      setError(null);
      setUploadResult(null);
      setAiResult(null);
    },
    [],
  );

  const handleRemovePhoto = useCallback((angulo: AnguloFoto) => {
    setCapturedByAngle((prev) => {
      const previous = prev[angulo];
      if (previous?.previewUrl) {
        URL.revokeObjectURL(previous.previewUrl);
        capturedUrlsRef.current.delete(previous.previewUrl);
      }
      const next = { ...prev };
      delete next[angulo];
      return next;
    });
  }, []);

  const handleResetAll = useCallback(() => {
    requestControllerRef.current?.abort();
    setCapturedByAngle((prev) => {
      for (const item of Object.values(prev)) {
        if (item?.previewUrl) {
          URL.revokeObjectURL(item.previewUrl);
          capturedUrlsRef.current.delete(item.previewUrl);
        }
      }
      return {};
    });
    setAllowBypassEdgeBlock(false);
    setUploadResult(null);
    setAiResult(null);
    setError(null);
    setWizardStep(2);
  }, []);

  const handleVehicleCreated = useCallback((created: VehicleSummaryResponse) => {
    setVehicles((prev) => [
      created,
      ...prev.filter((item) => item.id !== created.id),
    ]);
    setPatente(created.patente);
    setVehiclesError(null);
    setVehicleNotice(
      `Vehículo ${created.patente} (${created.vehiculo_descripcion}) registrado y seleccionado.`,
    );
  }, []);

  const handleOcrFileSelected = useCallback(
    async (file: File | null) => {
      if (!file) {
        return;
      }
      ocrControllerRef.current?.abort();
      const controller = new AbortController();
      ocrControllerRef.current = controller;

      setIsParsingOcr(true);
      setOcrError(null);
      setOcrNotice(null);
      setOcrDraft(null);
      setIncludeBudget(true);
      setBudgetSectionOpen(true);

      try {
        const res = await parseBudgetDocument(file, controller.signal);
        if (ocrControllerRef.current === controller) {
          setOcrDraft(res.data);
        }
      } catch (err) {
        if (ocrControllerRef.current === controller) {
          if (err instanceof ApiClientError && err.isAborted) {
            setOcrError("Lectura OCR cancelada por el usuario.");
          } else if (err instanceof ApiClientError) {
            setOcrError(err.message);
          } else {
            setOcrError(
              "No se pudo procesar el PDF o fotografía del presupuesto.",
            );
          }
        }
      } finally {
        if (ocrControllerRef.current === controller) {
          setIsParsingOcr(false);
          ocrControllerRef.current = null;
          if (ocrFileInputRef.current) {
            ocrFileInputRef.current.value = "";
          }
        }
      }
    },
    [],
  );

  const handleConfirmOcrDraft = useCallback(() => {
    if (!ocrDraft) {
      return;
    }
    setIncludeBudget(true);
    setBudgetSectionOpen(true);
    setTallerNombre(ocrDraft.taller_nombre);
    setTallerCuit(ocrDraft.taller_cuit ?? null);
    setObservacionesTaller(ocrDraft.observaciones_taller ?? null);
    setNumeroPresupuesto(ocrDraft.numero_presupuesto);
    setBudgetItems(
      ocrDraft.items.map((item) => ({
        codigo_pieza: item.codigo_pieza,
        descripcion_taller: item.descripcion_taller,
        accion_cotizada: item.accion_cotizada,
        horas_chapa_cotizadas: item.horas_chapa_cotizadas,
        panos_pintura_cotizados: item.panos_pintura_cotizados,
        costo_repuesto_cotizado: item.costo_repuesto_cotizado,
        costo_mano_obra_cotizado: item.costo_mano_obra_cotizado,
        subtotal_item_cotizado: item.subtotal_item_cotizado,
      })),
    );
    setOcrNotice(
      `Borrador OCR aplicado (${ocrDraft.items.length} ítem(s) · ${formatArs(ocrDraft.total_presupuestado)}). Podés editar cualquier valor antes de guardar el siniestro.`,
    );
    setOcrDraft(null);
  }, [ocrDraft]);

  const handleDiscardOcrDraft = useCallback(() => {
    setOcrDraft(null);
    setOcrError(null);
  }, []);

  const capturedEntries = useMemo(
    () =>
      CAPTURE_STEPS.map((step) => ({
        angulo: step.angulo,
        result: capturedByAngle[step.angulo],
      })).filter(
        (entry): entry is { angulo: AnguloFoto; result: CompressedImageResult } =>
          Boolean(entry.result),
      ),
    [capturedByAngle],
  );

  const hasInvalidPhotos = capturedEntries.some((e) => !e.result.edgePassed);
  const totalBudgetCents = budgetItems.reduce(
    (acc, item) => acc + toCents(item.subtotal_item_cotizado),
    0,
  );
  const totalOriginalBytes = capturedEntries.reduce(
    (acc, e) => acc + e.result.originalBytes,
    0,
  );
  const totalCompressedBytes = capturedEntries.reduce(
    (acc, e) => acc + e.result.compressedBytes,
    0,
  );

  const selectedClaim =
    claims.find((c) => c.id === selectedClaimId) ?? null;

  const canUploadRole =
    userRole === "TALLER" ||
    userRole === "PERITO_AUDITOR" ||
    userRole === "GERENTE_ANTIFRAUDE";
  const canAnalyzeRole =
    userRole === "PERITO_AUDITOR" || userRole === "GERENTE_ANTIFRAUDE";
  const canCreateVehicleRole =
    userRole === "PERITO_AUDITOR" || userRole === "GERENTE_ANTIFRAUDE";
  const isStep1Valid =
    mode === "existing"
      ? Boolean(selectedClaimId)
      : patente.trim().length >= 5 && relatoDenuncia.trim().length >= 5;

  const canSubmitPack =
    canUploadRole &&
    !isSubmitting &&
    !isAnalyzing &&
    capturedEntries.length > 0 &&
    (!hasInvalidPhotos || allowBypassEdgeBlock) &&
    isStep1Valid;

  const handleAddBudgetItem = () => {
    setBudgetItems((prev) => [
      ...prev,
      {
        codigo_pieza: "PIEZA_PARAGOLPES_DEL",
        descripcion_taller: "Pintura de paño adicional",
        accion_cotizada: "REPARAR_Y_PINTAR",
        horas_chapa_cotizadas: "0.00",
        panos_pintura_cotizados: "1.00",
        costo_repuesto_cotizado: "0.00",
        costo_mano_obra_cotizado: "90000.00",
        subtotal_item_cotizado: "90000.00",
      },
    ]);
  };

  const handleUpdateBudgetItem = (
    idx: number,
    patch: Partial<BudgetItemCreateRequest>,
  ) => {
    setBudgetItems((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    );
  };

  const handleRemoveBudgetItem = (idx: number) => {
    setBudgetItems((prev) =>
      prev.length <= 1 ? prev : prev.filter((_, i) => i !== idx),
    );
  };

  const handleSubmitEvidence = async () => {
    requestControllerRef.current?.abort();
    const controller = new AbortController();
    requestControllerRef.current = controller;

    setIsSubmitting(true);
    setError(null);
    setUploadResult(null);
    setAiResult(null);

    try {
      let targetClaimId = selectedClaimId;
      let targetClaimNum = selectedClaim?.numero_siniestro ?? null;

      if (mode === "new") {
        const parsedDate = new Date(fechaOcurrencia);
        const occurrenceIso = Number.isNaN(parsedDate.getTime())
          ? new Date().toISOString()
          : parsedDate.toISOString();

        const created = await createClaim(
          {
            patente: patente.trim().toUpperCase(),
            fecha_ocurrencia: occurrenceIso,
            relato_denuncia: relatoDenuncia.trim(),
            presupuesto_taller: includeBudget
              ? {
                  taller_nombre: tallerNombre.trim() || "Taller Homologado",
                  ...(tallerCuit?.trim()
                    ? { taller_cuit: tallerCuit.trim() }
                    : {}),
                  numero_presupuesto:
                    numeroPresupuesto.trim() || `PRE-${Date.now()}`,
                  moneda: "ARS",
                  ...(observacionesTaller?.trim()
                    ? { observaciones_taller: observacionesTaller.trim() }
                    : {}),
                  items: budgetItems.map((item) => ({
                    ...item,
                    horas_chapa_cotizadas: normalizeDecimalInput(
                      item.horas_chapa_cotizadas,
                    ),
                    panos_pintura_cotizados: normalizeDecimalInput(
                      item.panos_pintura_cotizados,
                    ),
                    costo_repuesto_cotizado: normalizeDecimalInput(
                      item.costo_repuesto_cotizado,
                    ),
                    costo_mano_obra_cotizado: normalizeDecimalInput(
                      item.costo_mano_obra_cotizado,
                    ),
                    subtotal_item_cotizado: normalizeDecimalInput(
                      item.subtotal_item_cotizado,
                    ),
                  })),
                }
              : null,
          },
          controller.signal,
        );
        targetClaimId = created.data.id;
        targetClaimNum = created.data.numero_siniestro;
        setSelectedClaimId(targetClaimId);
        setCreatedClaimNumber(targetClaimNum);
      }

      if (!targetClaimId) {
        throw new ApiClientError(
          "Seleccioná o creá un expediente antes de enviar fotografías.",
          { status: 422, code: "MISSING_CLAIM" },
        );
      }

      const uploaded = await uploadEvidencePack(
        targetClaimId,
        capturedEntries.map((entry) => ({
          file: entry.result.file,
          angulo: entry.angulo,
        })),
        controller.signal,
      );

      if (requestControllerRef.current === controller) {
        setUploadResult(uploaded.data);
      }
    } catch (err) {
      if (requestControllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "Error inesperado al cargar la evidencia fotográfica.",
              { code: "UPLOAD_ERROR" },
            ),
          );
        }
      }
    } finally {
      if (requestControllerRef.current === controller) {
        setIsSubmitting(false);
        requestControllerRef.current = null;
      }
    }
  };

  const handleRunVlmAnalysis = async () => {
    if (!uploadResult) {
      return;
    }
    requestControllerRef.current?.abort();
    const controller = new AbortController();
    requestControllerRef.current = controller;

    setIsAnalyzing(true);
    setError(null);

    try {
      const response = await analyzeClaimDamage(
        uploadResult.claim_id,
        { include_budget_context: true, prefer_failover: true },
        controller.signal,
      );
      if (requestControllerRef.current === controller) {
        setAiResult(response.data);
      }
    } catch (err) {
      if (requestControllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "No fue posible completar el análisis automático de daños.",
              { code: "ANALYZE_ERROR" },
            ),
          );
        }
      }
    } finally {
      if (requestControllerRef.current === controller) {
        setIsAnalyzing(false);
        requestControllerRef.current = null;
      }
    }
  };

  const claimLabel =
    mode === "existing"
      ? selectedClaim?.numero_siniestro ?? "Siniestro"
      : createdClaimNumber ?? "Nuevo siniestro";

  const claimContextText =
    mode === "existing" && selectedClaim
      ? `${selectedClaim.numero_siniestro} · ${selectedClaim.patente}`
      : `${createdClaimNumber ?? "Nuevo siniestro"} · ${patente}`;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      {/* Cabecera compacta + indicador de 3 pasos del Wizard */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onBackToInbox}
            aria-label="Volver a Siniestros"
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Siniestros</span>
          </button>
          <h1 className="text-lg font-semibold text-white">Nueva auditoría</h1>
        </div>

        <nav aria-label="Pasos de captura" className="flex items-center gap-1.5 text-xs">
          {[
            { id: 1 as const, label: "1. Expediente" },
            { id: 2 as const, label: `2. Fotos (${capturedEntries.length})` },
            { id: 3 as const, label: "3. Envío" },
          ].map((step) => {
            const isCurrent = wizardStep === step.id;
            const isReachable =
              step.id === 1 ||
              (step.id === 2 && isStep1Valid) ||
              (step.id === 3 && isStep1Valid && capturedEntries.length > 0);
            return (
              <button
                key={step.id}
                type="button"
                disabled={!isReachable}
                onClick={() => setWizardStep(step.id)}
                className={`rounded-full border px-3 py-1 font-medium transition-colors ${
                  isCurrent
                    ? "border-sky-500/50 bg-sky-500/20 text-sky-200"
                    : isReachable
                      ? "border-slate-700 bg-[#111827] text-slate-300 hover:border-slate-600"
                      : "cursor-not-allowed border-slate-800 bg-[#0b1120] text-slate-600"
                }`}
              >
                {step.label}
              </button>
            );
          })}
        </nav>
      </div>

      {!canUploadRole ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/35 p-3.5 text-xs text-amber-100"
        >
          <ShieldAlert
            className="mt-0.5 h-4 w-4 shrink-0 text-amber-400"
            aria-hidden="true"
          />
          <span>
            Perfil de solo lectura para carga de evidencia. Podés probar el asistente
            de cámara, pero el envío requiere perfil <strong>Taller</strong> o{" "}
            <strong>Perito</strong>.
          </span>
        </div>
      ) : null}

      {error ? (
        <ErrorAlert error={error} onDismiss={() => setError(null)} />
      ) : null}

      {/* PASO 1 · Expediente y presupuesto */}
      {wizardStep === 1 ? (
        <section className="rounded-xl border border-slate-800 bg-[#111827] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-white">
              Seleccioná o creá un expediente
            </h2>
            <div className="inline-flex rounded-lg border border-slate-700 bg-[#0b1120] p-1 text-xs">
              <button
                type="button"
                onClick={() => setMode("existing")}
                className={`rounded-md px-3 py-1.5 font-medium transition-colors ${
                  mode === "existing"
                    ? "bg-sky-500 text-slate-950"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                Existente
              </button>
              <button
                type="button"
                onClick={() => setMode("new")}
                className={`rounded-md px-3 py-1.5 font-medium transition-colors ${
                  mode === "new"
                    ? "bg-sky-500 text-slate-950"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                Nuevo siniestro
              </button>
            </div>
          </div>

          {mode === "existing" ? (
            <div>
              <label
                htmlFor="existing-claim-select"
                className="mb-1.5 block text-xs font-medium text-slate-300"
              >
                Expediente activo
              </label>
              <select
                id="existing-claim-select"
                value={selectedClaimId}
                onChange={(e) => setSelectedClaimId(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2.5 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
              >
                <option value="">Seleccioná un expediente…</option>
                {claims.map((claim) => (
                  <option key={claim.id} value={claim.id}>
                    {claim.numero_siniestro} · {claim.patente} ·{" "}
                    {claim.vehiculo_descripcion}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <label
                      htmlFor="claim-patente"
                      className="block text-xs font-medium text-slate-300"
                    >
                      Vehículo asegurado
                    </label>
                    {canCreateVehicleRole ? (
                      <button
                        type="button"
                        onClick={() => setVehicleCreateOpen(true)}
                        className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 text-[11px] font-semibold text-sky-300 transition-colors hover:bg-sky-500/20"
                      >
                        <Plus className="h-3 w-3" aria-hidden="true" />
                        <span>+ Nuevo vehículo</span>
                      </button>
                    ) : null}
                  </div>
                  {isLoadingVehicles ? (
                    <div className="h-[38px] animate-pulse rounded-lg border border-slate-700 bg-[#0b1120]" />
                  ) : vehicles.length > 0 ? (
                    <select
                      id="claim-patente"
                      value={patente}
                      onChange={(e) => setPatente(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
                    >
                      {vehicles.map((v) => (
                        <option key={v.id} value={v.patente}>
                          {v.patente} · {v.vehiculo_descripcion} · Póliza{" "}
                          {v.poliza.numero_poliza}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <div className="rounded-lg border border-dashed border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-slate-300">
                      {vehiclesError ? (
                        <span className="text-rose-300">{vehiclesError}</span>
                      ) : canCreateVehicleRole ? (
                        <span>
                          No hay vehículos con póliza vigente. Usá{" "}
                          <strong>+ Nuevo vehículo</strong> para dar de alta uno.
                        </span>
                      ) : (
                        <span>
                          No hay vehículos con póliza vigente. Solicitá el alta al
                          Perito Auditor.
                        </span>
                      )}
                    </div>
                  )}
                  {vehicleNotice ? (
                    <p
                      role="status"
                      className="mt-1.5 text-[11px] font-medium text-emerald-300"
                    >
                      {vehicleNotice}
                    </p>
                  ) : null}
                </div>

                <div>
                  <label
                    htmlFor="claim-occurrence-date"
                    className="mb-1 block text-xs font-medium text-slate-300"
                  >
                    Fecha y hora del siniestro
                  </label>
                  <input
                    id="claim-occurrence-date"
                    type="datetime-local"
                    value={fechaOcurrencia}
                    onChange={(e) => setFechaOcurrencia(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="claim-relato"
                  className="mb-1 block text-xs font-medium text-slate-300"
                >
                  Relato del siniestro
                </label>
                <textarea
                  id="claim-relato"
                  rows={2}
                  value={relatoDenuncia}
                  onChange={(e) => setRelatoDenuncia(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
                />
              </div>

              <details
                open={budgetSectionOpen}
                onToggle={(e) => setBudgetSectionOpen(e.currentTarget.open)}
                className="ui-details rounded-xl border border-slate-800 bg-[#0b1120] p-3.5"
              >
                <summary className="justify-between text-xs font-semibold text-slate-200">
                  <span>
                    Presupuesto del taller (
                    {includeBudget
                      ? formatArs(centsToDecimalString(totalBudgetCents), {
                          decimals: 0,
                        })
                      : "Opcional"}
                    )
                  </span>
                </summary>

                <div className="mt-3 space-y-3">
                  <div className="flex flex-col gap-2 rounded-lg border border-sky-500/25 bg-[#111827] p-3 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <p className="text-xs font-medium text-slate-200">
                        Prellenado inteligente desde presupuesto del taller
                      </p>
                      <p className="text-[11px] text-slate-400">
                        Subí un PDF o fotografía del presupuesto (máx. 10 MB) y
                        confirmá los importes antes de guardar.
                      </p>
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      <input
                        ref={ocrFileInputRef}
                        type="file"
                        accept=".pdf,application/pdf,image/jpeg,image/png,image/webp"
                        className="sr-only"
                        aria-label="Importar presupuesto desde PDF o foto"
                        onChange={(e) =>
                          void handleOcrFileSelected(e.target.files?.[0] ?? null)
                        }
                      />
                      <button
                        type="button"
                        disabled={isParsingOcr}
                        onClick={() => ocrFileInputRef.current?.click()}
                        className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 transition-colors hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {isParsingOcr
                            ? "Analizando documento…"
                            : "Importar desde PDF/Foto"}
                        </span>
                      </button>
                      {isParsingOcr ? (
                        <button
                          type="button"
                          onClick={() => ocrControllerRef.current?.abort()}
                          className="inline-flex min-h-9 cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-700"
                        >
                          <X className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Cancelar</span>
                        </button>
                      ) : null}
                    </div>
                  </div>

                  {ocrError ? (
                    <div
                      role="alert"
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200"
                    >
                      {ocrError}
                    </div>
                  ) : null}

                  {ocrNotice ? (
                    <div
                      role="status"
                      className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-xs text-emerald-200"
                    >
                      {ocrNotice}
                    </div>
                  ) : null}

                  {ocrDraft ? (
                    <div className="space-y-3 rounded-xl border border-amber-500/40 bg-[#111827] p-3.5">
                      <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                          <p className="text-xs font-semibold text-white">
                            Confirmación requerida: borrador extraído ({ocrDraft.source_filename})
                          </p>
                          <p className="text-[11px] text-slate-400">
                            {ocrDraft.taller_nombre} · {ocrDraft.numero_presupuesto} · Motor:{" "}
                            <span className="font-mono text-sky-300">
                              {ocrDraft.llm_backend}
                            </span>{" "}
                            ({ocrDraft.latency_ms} ms)
                          </p>
                        </div>
                        <span className="font-mono text-sm font-semibold text-emerald-300">
                          {formatArs(ocrDraft.total_presupuestado)}
                        </span>
                      </div>

                      {ocrDraft.prompt_injection_detected ? (
                        <div
                          role="alert"
                          className="flex items-start gap-2 rounded-lg border border-rose-500/50 bg-rose-500/15 p-2.5 text-xs text-rose-200"
                        >
                          <ShieldAlert
                            className="mt-0.5 h-4 w-4 shrink-0"
                            aria-hidden="true"
                          />
                          <div>
                            <p className="font-semibold">
                              Contenido sospechoso neutralizado (OWASP LLM01)
                            </p>
                            <p className="text-[11px] text-rose-200/90">
                              El documento contenía directivas ignoradas por el
                              sanitizador. Verificá cada importe manualmente antes
                              de confirmar.
                            </p>
                          </div>
                        </div>
                      ) : null}

                      {ocrDraft.warnings.length > 0 ? (
                        <div className="flex items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-[11px] text-amber-200">
                          <AlertTriangle
                            className="mt-0.5 h-3.5 w-3.5 shrink-0"
                            aria-hidden="true"
                          />
                          <ul className="list-disc space-y-0.5 pl-4">
                            {ocrDraft.warnings.map((warn, wIdx) => (
                              <li key={wIdx}>{warn}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      <ul className="divide-y divide-slate-800 rounded-lg border border-slate-800 bg-[#0b1120] text-xs">
                        {ocrDraft.items.map((item, idx) => (
                          <li
                            key={`${item.codigo_pieza}-${idx}`}
                            className="flex items-center justify-between gap-2 px-3 py-2"
                          >
                            <div className="min-w-0">
                              <p className="truncate font-medium text-slate-100">
                                {PIECE_LABELS[item.codigo_pieza]}
                              </p>
                              <p className="truncate text-[11px] text-slate-400">
                                {ACTION_LABELS[item.accion_cotizada]} ·{" "}
                                {item.descripcion_taller}
                              </p>
                            </div>
                            <span className="shrink-0 font-mono text-emerald-300">
                              {formatArs(item.subtotal_item_cotizado)}
                            </span>
                          </li>
                        ))}
                      </ul>

                      <div className="flex flex-wrap justify-end gap-2">
                        <button
                          type="button"
                          onClick={handleDiscardOcrDraft}
                          className="cursor-pointer rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
                        >
                          Descartar borrador
                        </button>
                        <button
                          type="button"
                          onClick={handleConfirmOcrDraft}
                          className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Confirmar y completar formulario</span>
                        </button>
                      </div>
                    </div>
                  ) : null}

                  <label className="flex items-center gap-2 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={includeBudget}
                      onChange={(e) => setIncludeBudget(e.target.checked)}
                    />
                    <span>Adjuntar presupuesto estructurado del taller</span>
                  </label>

                  {includeBudget ? (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div>
                          <label
                            htmlFor="budget-taller-name"
                            className="mb-1 block text-[11px] text-slate-400"
                          >
                            Taller homologado
                          </label>
                          <select
                            id="budget-taller-name"
                            value={tallerNombre}
                            onChange={(e) => setTallerNombre(e.target.value)}
                            className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs text-slate-100"
                          >
                            {workshops.map((w) => (
                              <option key={w.id} value={w.nombre_completo}>
                                {w.taller_codigo ? `${w.taller_codigo} · ` : ""}
                                {w.nombre_completo}
                              </option>
                            ))}
                            {tallerNombre &&
                            !workshops.some(
                              (w) => w.nombre_completo === tallerNombre,
                            ) ? (
                              <option value={tallerNombre}>
                                {tallerNombre}
                              </option>
                            ) : null}
                          </select>
                        </div>
                        <div>
                          <label
                            htmlFor="budget-number"
                            className="mb-1 block text-[11px] text-slate-400"
                          >
                            N° Presupuesto
                          </label>
                          <input
                            id="budget-number"
                            type="text"
                            value={numeroPresupuesto}
                            onChange={(e) => setNumeroPresupuesto(e.target.value)}
                            className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs text-slate-100"
                          />
                        </div>
                      </div>

                      <div className="space-y-2">
                        {budgetItems.map((item, idx) => (
                          <div
                            key={`${item.codigo_pieza}-${idx}`}
                            className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-[#111827] p-3 sm:grid-cols-12"
                          >
                            <div className="sm:col-span-5">
                              <label className="mb-1 block text-[10px] text-slate-400">
                                Pieza
                              </label>
                              <select
                                value={item.codigo_pieza}
                                onChange={(e) =>
                                  handleUpdateBudgetItem(idx, {
                                    codigo_pieza: e.target.value as PieceCode,
                                  })
                                }
                                className="w-full rounded border border-slate-700 bg-[#0b1120] px-2 py-1.5 text-xs text-slate-100"
                              >
                                {PIECE_OPTIONS.map((p) => (
                                  <option key={p} value={p}>
                                    {PIECE_LABELS[p]}
                                  </option>
                                ))}
                              </select>
                            </div>

                            <div className="sm:col-span-4">
                              <label className="mb-1 block text-[10px] text-slate-400">
                                Trabajo cotizado
                              </label>
                              <select
                                value={item.accion_cotizada}
                                onChange={(e) => {
                                  const nextAction = e.target
                                    .value as TechnicalAction;
                                  const patch: Partial<BudgetItemCreateRequest> =
                                    {
                                      accion_cotizada: nextAction,
                                    };
                                  if (
                                    nextAction === "REEMPLAZAR" &&
                                    toCents(item.costo_repuesto_cotizado) === 0
                                  ) {
                                    patch.costo_repuesto_cotizado =
                                      item.subtotal_item_cotizado;
                                    patch.costo_mano_obra_cotizado = "0.00";
                                  } else if (
                                    nextAction !== "REEMPLAZAR" &&
                                    toCents(item.costo_mano_obra_cotizado) === 0
                                  ) {
                                    patch.costo_repuesto_cotizado = "0.00";
                                    patch.costo_mano_obra_cotizado =
                                      item.subtotal_item_cotizado;
                                  }
                                  handleUpdateBudgetItem(idx, patch);
                                }}
                                className="w-full rounded border border-slate-700 bg-[#0b1120] px-2 py-1.5 text-xs text-slate-100"
                              >
                                {ACTION_OPTIONS.map((act) => (
                                  <option key={act} value={act}>
                                    {ACTION_LABELS[act]}
                                  </option>
                                ))}
                              </select>
                            </div>

                            <div className="sm:col-span-3">
                              <label className="mb-1 block text-[10px] text-slate-400">
                                Subtotal ARS
                              </label>
                              <div className="flex items-center gap-1">
                                <input
                                  type="text"
                                  inputMode="decimal"
                                  value={item.subtotal_item_cotizado}
                                  onChange={(e) =>
                                    handleUpdateBudgetItem(
                                      idx,
                                      item.accion_cotizada === "REEMPLAZAR"
                                        ? {
                                            subtotal_item_cotizado:
                                              e.target.value,
                                            costo_repuesto_cotizado:
                                              e.target.value,
                                            costo_mano_obra_cotizado: "0.00",
                                          }
                                        : {
                                            subtotal_item_cotizado:
                                              e.target.value,
                                            costo_repuesto_cotizado: "0.00",
                                            costo_mano_obra_cotizado:
                                              e.target.value,
                                          },
                                    )
                                  }
                                  className="w-full rounded border border-slate-700 bg-[#0b1120] px-2 py-1.5 font-mono text-xs text-slate-100"
                                />
                                <button
                                  type="button"
                                  aria-label="Quitar ítem"
                                  disabled={budgetItems.length <= 1}
                                  onClick={() => handleRemoveBudgetItem(idx)}
                                  className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded border border-slate-700 text-slate-400 hover:text-rose-300 disabled:opacity-40"
                                >
                                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                                </button>
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>

                      <button
                        type="button"
                        onClick={handleAddBudgetItem}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-slate-800"
                      >
                        <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Agregar pieza</span>
                      </button>
                    </div>
                  ) : null}
                </div>
              </details>
            </div>
          )}

          <div className="flex justify-end border-t border-slate-800 pt-3">
            <button
              type="button"
              disabled={!isStep1Valid}
              onClick={() => setWizardStep(2)}
              className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span>Continuar a fotos</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </section>
      ) : null}

      {/* PASO 2 · Captura Guiada Limpia */}
      {wizardStep === 2 ? (
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#111827] px-4 py-2.5 text-xs">
            <span className="truncate text-slate-300">
              Expediente:{" "}
              <strong className="font-mono text-white">{claimContextText}</strong>
            </span>
            <button
              type="button"
              onClick={() => setWizardStep(1)}
              className="shrink-0 font-medium text-sky-300 hover:text-sky-200"
            >
              Cambiar
            </button>
          </div>

          <GuidedCamera
            claimLabel={claimLabel}
            capturedByAngle={capturedByAngle}
            allowBypassEdgeBlock={allowBypassEdgeBlock}
            onToggleBypassEdgeBlock={setAllowBypassEdgeBlock}
            onCapturePhoto={handleCapturePhoto}
            onRemovePhoto={handleRemovePhoto}
            disabled={isSubmitting || isAnalyzing}
          />

          <div className="mx-auto flex max-w-md items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setWizardStep(1)}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Expediente</span>
            </button>

            <button
              type="button"
              disabled={capturedEntries.length === 0}
              onClick={() => setWizardStep(3)}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <span>Continuar a envío ({capturedEntries.length})</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      ) : null}

      {/* PASO 3 · Revisión y Envío */}
      {wizardStep === 3 ? (
        <div className="space-y-4">
          <section className="rounded-xl border border-slate-800 bg-[#111827] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-white">
                  Revisión y envío ({capturedEntries.length} fotos)
                </h2>
                <p className="text-xs text-slate-400">
                  Expediente <span className="font-mono text-slate-200">{claimContextText}</span>
                </p>
              </div>

              {capturedEntries.length > 0 ? (
                <span className="font-mono text-xs text-emerald-300">
                  {formatBytes(totalOriginalBytes)} →{" "}
                  {formatBytes(totalCompressedBytes)}
                </span>
              ) : null}
            </div>

            {capturedEntries.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-700 bg-[#0b1120] p-4 text-xs text-slate-400">
                No hay fotografías cargadas. Volvé al paso anterior para capturar al
                menos una foto.
              </p>
            ) : (
              <ul className="space-y-2 text-xs">
                {capturedEntries.map(({ angulo, result }) => (
                  <li
                    key={angulo}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#0b1120] px-3 py-2"
                  >
                    <span className="font-medium text-slate-200">
                      {ANGLE_LABELS[angulo]}
                    </span>
                    <div className="flex items-center gap-2.5">
                      <span className="font-mono text-[11px] text-slate-400">
                        {formatBytes(result.originalBytes)} →{" "}
                        {formatBytes(result.compressedBytes)} (-
                        {result.savingsPercent}%)
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                          result.edgePassed
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {result.edgePassed ? "Lista" : "Revisar"}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-slate-800 pt-3">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={isSubmitting || isAnalyzing}
                  onClick={() => setWizardStep(2)}
                  className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
                >
                  <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Fotos</span>
                </button>

                <button
                  type="button"
                  disabled={isSubmitting || isAnalyzing}
                  onClick={handleResetAll}
                  className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Reiniciar</span>
                </button>
              </div>

              <div className="flex items-center gap-2">
                {isSubmitting || isAnalyzing ? (
                  <button
                    type="button"
                    onClick={() => requestControllerRef.current?.abort()}
                    className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-rose-500/45 bg-rose-500/15 px-3 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                    <span>Cancelar</span>
                  </button>
                ) : null}

                <button
                  type="button"
                  disabled={!canSubmitPack}
                  onClick={() => void handleSubmitEvidence()}
                  className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {isSubmitting ? "Enviando evidencia…" : "Enviar evidencia"}
                  </span>
                </button>
              </div>
            </div>
          </section>

          {uploadResult ? (
            <section
              data-testid="upload-pack-confirmation"
              className="rounded-xl border border-emerald-500/40 bg-emerald-950/20 p-5 space-y-3"
            >
              <div className="flex items-center gap-2 text-emerald-300">
                <FileCheck2 className="h-5 w-5" aria-hidden="true" />
                <h3 className="text-sm font-semibold">
                  Evidencia recibida y validada ({uploadResult.uploaded_count}{" "}
                  {uploadResult.uploaded_count === 1 ? "foto" : "fotos"})
                </h3>
              </div>

              <ul className="space-y-1.5 text-xs text-slate-200">
                {uploadResult.fotos.map((foto) => (
                  <li
                    key={foto.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#0b1120] px-3 py-2"
                  >
                    <span className="font-medium">{ANGLE_LABELS[foto.angulo]}</span>
                    <span className="font-mono text-[11px] text-slate-400">
                      {formatBytes(foto.tamano_bytes_webp)}
                    </span>
                  </li>
                ))}
              </ul>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                {canAnalyzeRole ? (
                  <button
                    type="button"
                    disabled={isAnalyzing}
                    onClick={() => void handleRunVlmAnalysis()}
                    className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-sky-500/45 bg-sky-500/20 px-3.5 py-2 text-xs font-semibold text-sky-200 hover:bg-sky-500/30 disabled:opacity-50"
                  >
                    <Cpu className="h-4 w-4" aria-hidden="true" />
                    <span>
                      {isAnalyzing ? "Analizando daños…" : "Analizar daños con IA"}
                    </span>
                  </button>
                ) : (
                  <p className="w-full text-xs text-slate-300">
                    Evidencia registrada. El cuerpo de peritos de la aseguradora
                    realizará el análisis técnico.
                  </p>
                )}

                <button
                  type="button"
                  onClick={() => onOpenConsole(uploadResult.claim_id)}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
                >
                  <span>
                    {canAnalyzeRole
                      ? "Abrir en Consola Perito"
                      : "Ver seguimiento del siniestro"}
                  </span>
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </section>
          ) : null}

          {aiResult ? (
            <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sky-500/40 bg-sky-950/20 p-4 text-xs text-slate-200">
              <div className="flex items-center gap-2">
                <CheckCircle2
                  className="h-4 w-4 shrink-0 text-sky-400"
                  aria-hidden="true"
                />
                <span>
                  Análisis completado ·{" "}
                  <strong>{aiResult.detected_damages.length}</strong>{" "}
                  {aiResult.detected_damages.length === 1
                    ? "pieza con daño detectada"
                    : "piezas con daño detectadas"}
                </span>
              </div>

              <button
                type="button"
                onClick={() => onOpenConsole(aiResult.claim_id)}
                className="font-semibold text-sky-300 hover:text-sky-200"
              >
                Ver dictamen en Consola →
              </button>
            </section>
          ) : null}
        </div>
      ) : null}

      <VehicleCreateModal
        open={vehicleCreateOpen}
        onClose={() => setVehicleCreateOpen(false)}
        onCreated={handleVehicleCreated}
      />
    </div>
  );
}
