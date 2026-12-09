import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Cpu,
  FileCheck2,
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
  uploadEvidencePack,
} from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import {
  CAPTURE_STEPS,
  GuidedCamera,
  type CapturedPhotoMap,
} from "../components/GuidedCamera";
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
  type PieceCode,
  type TechnicalAction,
  type UserRole,
  type VisionDamageAssessmentResponse,
} from "../types/domain";
import type { CompressedImageResult } from "../utils/imageCompressor";

interface MobileCapturePageProps {
  userRole: UserRole;
  initialClaimId: string | null;
  onOpenConsole: (claimId: string) => void;
  onBackToInbox: () => void;
}

const DEMO_VEHICLES = [
  { patente: "AF-324-KP", label: "AF-324-KP · Peugeot 208 Feline MT 2023" },
  { patente: "AG-112-TR", label: "AG-112-TR · VW Cronos Precision 2022" },
  { patente: "AF-901-MM", label: "AF-901-MM · Toyota Hilux SRX 2024" },
  { patente: "AE-550-ZX", label: "AE-550-ZX · Peugeot 208 Allure 2023" },
];

const PIECE_OPTIONS = Object.keys(PIECE_LABELS) as PieceCode[];
const ACTION_OPTIONS: TechnicalAction[] = [
  "REPARAR_Y_PINTAR",
  "REEMPLAZAR",
  "PULIR_Y_ABRILLANTAR",
];

function toCents(raw: string): number {
  const cleaned = raw.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned)) {
    return 0;
  }
  const [intPart, fracPart = ""] = cleaned.split(".");
  return Number(intPart) * 100 + Number(`${fracPart}00`.slice(0, 2));
}

function centsToDecimalString(cents: number): string {
  const safe = Math.max(0, Math.round(cents));
  const intPart = Math.floor(safe / 100);
  const fracPart = String(safe % 100).padStart(2, "0");
  return `${intPart}.${fracPart}`;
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
  onOpenConsole,
  onBackToInbox,
}: MobileCapturePageProps) {
  const [claims, setClaims] = useState<ClaimSummaryResponse[]>([]);
  const [mode, setMode] = useState<"existing" | "new">(
    initialClaimId ? "existing" : "existing",
  );
  const [selectedClaimId, setSelectedClaimId] = useState<string>(
    initialClaimId ?? "",
  );
  const [patente, setPatente] = useState("AF-324-KP");
  const [fechaOcurrencia, setFechaOcurrencia] = useState(defaultOccurrenceLocal);
  const [relatoDenuncia, setRelatoDenuncia] = useState(
    "Roce lateral delantero izquierdo durante maniobra en estacionamiento.",
  );

  const [includeBudget, setIncludeBudget] = useState(true);
  const [tallerNombre, setTallerNombre] = useState("Taller Homologado Central");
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
  const [activeStage, setActiveStage] = useState<1 | 2 | 3 | 4>(1);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [uploadResult, setUploadResult] =
    useState<EvidenceUploadPackResponse | null>(null);
  const [aiResult, setAiResult] =
    useState<VisionDamageAssessmentResponse | null>(null);
  const [createdClaimNumber, setCreatedClaimNumber] = useState<string | null>(
    null,
  );

  const requestControllerRef = useRef<AbortController | null>(null);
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
        // El flujo permite reintentar o usar modo creación
      });
    return () => {
      controller.abort();
    };
  }, [initialClaimId]);

  useEffect(() => {
    const urls = capturedUrlsRef.current;
    return () => {
      requestControllerRef.current?.abort();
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
    setActiveStage(1);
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
    userRole === "TALLER" || userRole === "PERITO_AUDITOR";
  const isNewModeValid =
    mode === "existing"
      ? Boolean(selectedClaimId)
      : patente.trim().length >= 5 && relatoDenuncia.trim().length >= 5;

  const canSubmitPack =
    canUploadRole &&
    !isSubmitting &&
    !isAnalyzing &&
    capturedEntries.length > 0 &&
    (!hasInvalidPhotos || allowBypassEdgeBlock) &&
    isNewModeValid;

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
    setActiveStage(2);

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
                  numero_presupuesto:
                    numeroPresupuesto.trim() || `PRE-${Date.now()}`,
                  moneda: "ARS",
                  items: budgetItems,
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
          "Debe seleccionar o crear un expediente antes de subir fotografías.",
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
        setActiveStage(3);
      }
    } catch (err) {
      if (requestControllerRef.current === controller) {
        setActiveStage(1);
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "Error inesperado durante la carga forense de evidencia.",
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
    setActiveStage(3);

    try {
      const response = await analyzeClaimDamage(
        uploadResult.claim_id,
        { include_budget_context: true, prefer_failover: true },
        controller.signal,
      );
      if (requestControllerRef.current === controller) {
        setAiResult(response.data);
        setActiveStage(4);
      }
    } catch (err) {
      if (requestControllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "No fue posible ejecutar el análisis perceptual VLM.",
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

  const stageItems = [
    { id: 1, label: "1. Compresión WebP 1024×1024 (Cliente)" },
    { id: 2, label: "2. Validación Forense CPU (OpenCV · USD 0)" },
    { id: 3, label: "3. Análisis Perceptual VLM" },
    { id: 4, label: "4. Expediente Listo para Auditoría CESVI" },
  ] as const;

  return (
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-slate-800 bg-[#111827] p-5 sm:flex-row sm:items-center">
        <div>
          <span className="rounded-md border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 text-xs font-semibold text-sky-300">
            Wireframe 1 · Captura Asistida en Calle / Taller
          </span>
          <h1 className="mt-2 text-xl font-semibold tracking-tight text-white sm:text-2xl">
            Asistente Guiado de Captura Móvil &amp; Compresión WebP
          </h1>
          <p className="mt-1 text-sm text-slate-300">
            Pre-escala imágenes a <strong>1024×1024 WebP</strong> en el navegador y valida nitidez
            óptica (Laplaciano &gt; 100) antes de consumir ancho de banda ni tokens IA.
          </p>
        </div>

        <button
          type="button"
          onClick={onBackToInbox}
          className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
        >
          <span>Volver a Bandeja SLA</span>
        </button>
      </section>

      {!canUploadRole ? (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-amber-500/40 bg-amber-950/35 p-4 text-sm text-amber-100"
        >
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" aria-hidden="true" />
          <div>
            <p className="font-semibold text-amber-200">
              Perfil de solo lectura para carga de evidencia ({userRole})
            </p>
            <p className="mt-0.5 text-xs text-amber-100/90">
              El envío de <code>POST /v1/claims</code> y{" "}
              <code>upload-pack</code> está habilitado para los roles{" "}
              <strong>TALLER</strong> y <strong>PERITO_AUDITOR</strong>. Puede probar el
              compresor WebP local en esta pantalla o cambiar de usuario en Login.
            </p>
          </div>
        </div>
      ) : null}

      <section
        aria-label="Progreso por etapas del pipeline"
        className="rounded-xl border border-slate-800 bg-[#111827] p-4"
      >
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
          {stageItems.map((st) => {
            const done = activeStage > st.id || (st.id === 1 && capturedEntries.length > 0 && !hasInvalidPhotos);
            const active = activeStage === st.id;
            return (
              <div
                key={st.id}
                className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs font-medium ${
                  done
                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                    : active
                      ? "border-sky-500/50 bg-sky-500/15 text-sky-200"
                      : "border-slate-800 bg-[#0b1120] text-slate-400"
                }`}
              >
                <CheckCircle2
                  className={`h-4 w-4 shrink-0 ${
                    done ? "text-emerald-400" : active ? "text-sky-400" : "text-slate-600"
                  }`}
                  aria-hidden="true"
                />
                <span>{st.label}</span>
              </div>
            );
          })}
        </div>
      </section>

      {error ? (
        <ErrorAlert error={error} onDismiss={() => setError(null)} />
      ) : null}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="xl:col-span-5">
          <GuidedCamera
            claimLabel={
              mode === "existing"
                ? selectedClaim?.numero_siniestro ?? "Siniestro"
                : createdClaimNumber ?? "Nuevo Alta"
            }
            capturedByAngle={capturedByAngle}
            allowBypassEdgeBlock={allowBypassEdgeBlock}
            onToggleBypassEdgeBlock={setAllowBypassEdgeBlock}
            onCapturePhoto={handleCapturePhoto}
            onRemovePhoto={handleRemovePhoto}
            disabled={isSubmitting || isAnalyzing}
          />
        </div>

        <div className="space-y-5 xl:col-span-7">
          <section className="rounded-xl border border-slate-800 bg-[#111827] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base font-semibold text-white">
                Datos del Siniestro y Presupuesto de Taller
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
                  Siniestro Existente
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
                  Nuevo Siniestro + Presupuesto
                </button>
              </div>
            </div>

            {mode === "existing" ? (
              <div>
                <label
                  htmlFor="existing-claim-select"
                  className="mb-1.5 block text-xs font-medium text-slate-300"
                >
                  Seleccionar expediente activo
                </label>
                <select
                  id="existing-claim-select"
                  value={selectedClaimId}
                  onChange={(e) => setSelectedClaimId(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2.5 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
                >
                  <option value="">Seleccione un expediente…</option>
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
                    <label
                      htmlFor="claim-patente"
                      className="mb-1 block text-xs font-medium text-slate-300"
                    >
                      Dominio / Patente del vehículo asegurado
                    </label>
                    <select
                      id="claim-patente"
                      value={patente}
                      onChange={(e) => setPatente(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
                    >
                      {DEMO_VEHICLES.map((v) => (
                        <option key={v.patente} value={v.patente}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label
                      htmlFor="claim-occurrence-date"
                      className="mb-1 block text-xs font-medium text-slate-300"
                    >
                      Fecha y hora de ocurrencia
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
                    Relato de denuncia del asegurado (protegido contra LLM01)
                  </label>
                  <textarea
                    id="claim-relato"
                    rows={2}
                    value={relatoDenuncia}
                    onChange={(e) => setRelatoDenuncia(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
                  />
                </div>

                <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label className="flex items-center gap-2 text-xs font-semibold text-slate-200">
                      <input
                        type="checkbox"
                        checked={includeBudget}
                        onChange={(e) => setIncludeBudget(e.target.checked)}
                      />
                      <span>Adjuntar Presupuesto Estructurado del Taller</span>
                    </label>
                    {includeBudget ? (
                      <span className="font-mono text-xs font-semibold text-sky-300">
                        Total cotizado: {formatArs(centsToDecimalString(totalBudgetCents))}
                      </span>
                    ) : null}
                  </div>

                  {includeBudget ? (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div>
                          <label
                            htmlFor="budget-taller-name"
                            className="mb-1 block text-[11px] text-slate-400"
                          >
                            Nombre del taller
                          </label>
                          <input
                            id="budget-taller-name"
                            type="text"
                            value={tallerNombre}
                            onChange={(e) => setTallerNombre(e.target.value)}
                            className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs text-slate-100"
                          />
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
                                Pieza CESVI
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
                                Acción cotizada
                              </label>
                              <select
                                value={item.accion_cotizada}
                                onChange={(e) =>
                                  handleUpdateBudgetItem(idx, {
                                    accion_cotizada: e.target
                                      .value as TechnicalAction,
                                  })
                                }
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
                                    handleUpdateBudgetItem(idx, {
                                      subtotal_item_cotizado: e.target.value,
                                      costo_mano_obra_cotizado: e.target.value,
                                    })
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
                        <span>Agregar pieza al presupuesto</span>
                      </button>
                    </div>
                  ) : null}
                </div>
              </div>
            )}

            <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-200">
                  Resumen de Lote WebP Listo para Subida ({capturedEntries.length} fotos)
                </span>
                {capturedEntries.length > 0 ? (
                  <span className="font-mono text-emerald-300">
                    {formatBytes(totalOriginalBytes)} →{" "}
                    {formatBytes(totalCompressedBytes)}
                  </span>
                ) : null}
              </div>

              {capturedEntries.length === 0 ? (
                <p className="mt-2 text-xs text-slate-400">
                  Capture al menos 1 fotografía en el asistente izquierdo para habilitar el envío
                  forense.
                </p>
              ) : (
                <ul className="mt-2 space-y-1.5 text-xs">
                  {capturedEntries.map(({ angulo, result }) => (
                    <li
                      key={angulo}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#111827] px-3 py-1.5"
                    >
                      <span className="font-medium text-slate-200">
                        {ANGLE_LABELS[angulo]}
                      </span>
                      <span className="font-mono text-[11px] text-slate-300">
                        {formatBytes(result.originalBytes)} →{" "}
                        {formatBytes(result.compressedBytes)} (-{result.savingsPercent}%) ·
                        Lapl. {result.laplacianVariance}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                          result.edgePassed
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {result.edgePassed ? "OK Borde" : "Bloqueada en Borde"}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                disabled={!canSubmitPack}
                onClick={() => void handleSubmitEvidence()}
                className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span>
                  {isSubmitting
                    ? "Validando en CPU y subiendo WebP…"
                    : "Enviar Evidencia Forense (upload-pack)"}
                </span>
              </button>

              {isSubmitting || isAnalyzing ? (
                <button
                  type="button"
                  onClick={() => requestControllerRef.current?.abort()}
                  className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-rose-500/45 bg-rose-500/15 px-3.5 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                  <span>Cancelar envío</span>
                </button>
              ) : null}

              <button
                type="button"
                disabled={isSubmitting || isAnalyzing}
                onClick={handleResetAll}
                className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Reiniciar captura</span>
              </button>
            </div>
          </section>

          {uploadResult ? (
            <section
              data-testid="upload-pack-confirmation"
              className="rounded-xl border border-emerald-500/40 bg-emerald-950/20 p-5 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-emerald-300">
                  <FileCheck2 className="h-5 w-5" aria-hidden="true" />
                  <h3 className="text-sm font-semibold">
                    Evidencia Aprobada por Barrera Forense CPU (HTTP 202 · Job{" "}
                    {uploadResult.job_id.slice(0, 8)})
                  </h3>
                </div>
                <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-200">
                  {uploadResult.queue_status}
                </span>
              </div>

              <div className="space-y-1.5 text-xs text-slate-200">
                {uploadResult.fotos.map((foto) => (
                  <div
                    key={foto.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#0b1120] px-3 py-2"
                  >
                    <span>
                      <strong>{ANGLE_LABELS[foto.angulo]}</strong> · Laplaciano OpenCV:{" "}
                      <strong className="text-emerald-300">
                        {foto.varianza_laplaciano}
                      </strong>{" "}
                      · Brillo: {foto.brillo_medio}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
                      SHA-256: {foto.sha256_raw.slice(0, 14)}… · WebP{" "}
                      {formatBytes(foto.tamano_bytes_webp)}
                    </span>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  disabled={isAnalyzing}
                  onClick={() => void handleRunVlmAnalysis()}
                  className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-sky-500/45 bg-sky-500/20 px-3.5 py-2 text-xs font-semibold text-sky-200 hover:bg-sky-500/30 disabled:opacity-50"
                >
                  <Cpu className="h-4 w-4" aria-hidden="true" />
                  <span>
                    {isAnalyzing
                      ? "Ejecutando VLM + pgvector…"
                      : "Ejecutar Análisis VLM (analyze-damage)"}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => onOpenConsole(uploadResult.claim_id)}
                  className="inline-flex min-h-10 items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
                >
                  <span>Abrir en Consola Perito</span>
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </section>
          ) : null}

          {aiResult ? (
            <section className="rounded-xl border border-sky-500/40 bg-sky-950/20 p-4 text-xs text-slate-200 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold text-sky-200">
                  Dictamen Perceptual VLM Completado ({aiResult.ai_execution_telemetry.vlm_backend} ·{" "}
                  {aiResult.ai_execution_telemetry.vlm_model_name})
                </p>
                <span className="font-mono text-sky-300">
                  {aiResult.ai_execution_telemetry.latency_ms} ms ·{" "}
                  {aiResult.ai_execution_telemetry.tokens_usage.total_tokens} tokens · USD{" "}
                  {aiResult.ai_execution_telemetry.estimated_cost_usd}
                </span>
              </div>
              <p className="text-slate-300">
                Piezas detectadas: <strong>{aiResult.detected_damages.length}</strong> · Similitud
                máxima pgvector:{" "}
                <strong className="font-mono">
                  {aiResult.fraud_and_duplicate_screening.max_cosine_similarity}
                </strong>
              </p>
            </section>
          ) : null}
        </div>
      </div>
    </div>
  );
}
