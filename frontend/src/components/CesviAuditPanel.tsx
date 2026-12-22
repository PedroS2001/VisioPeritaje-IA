import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  Edit3,
  FileCheck,
  Flame,
  Lock,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Wrench,
  X,
  XCircle,
} from "lucide-react";

import {
  adjustClaimSettlement,
  ApiClientError,
  calculateClaimSettlement,
  clearClaimFraudBlock,
  createClaimBudgetSupplement,
  downloadSettlementPdf,
  listWorkshops,
  rejectClaimFraud,
  signOffClaimSettlement,
} from "../api/client";
import { getDetectionBoxPalette } from "./DamageCanvas";
import { ErrorAlert } from "./ErrorAlert";
import {
  ACTION_LABELS,
  CLAIM_STATUS_LABELS,
  formatArs,
  formatDateTimeAr,
  LIQUIDATION_STATUS_LABELS,
  parseDecimalDisplay,
  PIECE_LABELS,
  SEVERITY_LABELS,
  type BudgetItemCreateRequest,
  type ClaimDetailResponse,
  type ItemAuditStatus,
  type LiquidacionEstado,
  type PieceCode,
  type SettlementAdjustRequest,
  type SettlementAuditLineItem,
  type SettlementResponse,
  type SignOffDecision,
  type TechnicalAction,
  type UserRole,
  type WorkshopOptionResponse,
} from "../types/domain";

interface CesviAuditPanelProps {
  claim: ClaimDetailResponse;
  userRole: UserRole;
  liveSettlement: SettlementResponse | null;
  selectedPieceCode: PieceCode | null;
  clearFraudRequestNonce?: number;
  rejectFraudRequestNonce?: number;
  onSelectPiece: (pieceCode: PieceCode | null) => void;
  onSettlementUpdated: (settlement: SettlementResponse) => void;
  onBudgetSupplementCreated?: () => void;
}

interface DisplayAuditLine {
  codigo_pieza: PieceCode;
  display_name: string;
  status: ItemAuditStatus;
  tallerSummary: string;
  cesviSummary: string;
  aiSeverityLabel: string | null;
  dotColor: string;
  cotizado_ars: string;
  homologado_ars: string;
  numero_parte_oem: string | null;
  ajuste_manual_aplicado: boolean;
  horas_chapa_baremo: string;
  panos_pintura_baremo: string;
  costo_repuesto_oem_ars: string;
  editable: boolean;
}

const SHORT_AUDIT_STATUS: Record<ItemAuditStatus, string> = {
  APROBADO_BAREMO: "Aprobada",
  OBJECION_AUTOMATICA_BAREMO: "Objeción",
  AJUSTADO_PANOS: "Ajustado",
  RECHAZADO_PIEZA_INTACTA: "Rechazada",
  EXCLUIDO_PREEXISTENCIA: "Preexistente",
};

function getAuditBadgeClass(status: ItemAuditStatus): string {
  switch (status) {
    case "APROBADO_BAREMO":
      return "border-emerald-500/45 bg-emerald-500/15 text-emerald-300";
    case "AJUSTADO_PANOS":
      return "border-amber-500/45 bg-amber-500/15 text-amber-300";
    case "OBJECION_AUTOMATICA_BAREMO":
      return "border-rose-500/45 bg-rose-500/15 text-rose-300";
    case "RECHAZADO_PIEZA_INTACTA":
      return "border-rose-500/50 bg-rose-950/60 text-rose-200";
    case "EXCLUIDO_PREEXISTENCIA":
      return "border-orange-500/45 bg-orange-500/15 text-orange-200";
  }
}

function buildDisplayLines(
  claim: ClaimDetailResponse,
  liveSettlement: SettlementResponse | null,
): DisplayAuditLine[] {
  const detections = claim.dictamenes_ia[0]?.detecciones ?? [];
  const getDotColor = (pieceCode: PieceCode): string => {
    const detIndex = detections.findIndex((d) => d.codigo_pieza === pieceCode);
    if (detIndex >= 0) {
      return getDetectionBoxPalette(detections[detIndex], detIndex, false).stroke;
    }
    return "#64748b";
  };

  if (liveSettlement) {
    return liveSettlement.desglose_auditoria.map(
      (item: SettlementAuditLineItem) => {
        const isExcluded =
          item.status === "EXCLUIDO_PREEXISTENCIA" ||
          item.status === "RECHAZADO_PIEZA_INTACTA";
        const tallerDetail = item.accion_cotizada
          ? `${ACTION_LABELS[item.accion_cotizada]} · ${item.horas_chapa_cotizadas}h chapa · ${item.panos_pintura_cotizados} paños`
          : "Sin ítem cotizado por taller";
        const cesviDetail = isExcluded
          ? item.nota
          : `${item.accion_oficial ? ACTION_LABELS[item.accion_oficial] : "Baremo CESVI"} · ${item.horas_chapa_baremo}h chapa · ${item.panos_pintura_baremo} paños`;
        const det = detections.find((d) => d.codigo_pieza === item.codigo_pieza);
        return {
          codigo_pieza: item.codigo_pieza,
          display_name: item.display_name,
          status: item.status,
          tallerSummary: tallerDetail,
          cesviSummary: cesviDetail,
          aiSeverityLabel: det ? SEVERITY_LABELS[det.severidad_fisica] : null,
          dotColor: getDotColor(item.codigo_pieza),
          cotizado_ars: item.cotizado_ars,
          homologado_ars: item.homologado_ars,
          numero_parte_oem: item.numero_parte_oem,
          ajuste_manual_aplicado: item.ajuste_manual_aplicado,
          horas_chapa_baremo: item.horas_chapa_baremo,
          panos_pintura_baremo: item.panos_pintura_baremo,
          costo_repuesto_oem_ars: item.costo_repuesto_oem_ars,
          editable: !isExcluded,
        };
      },
    );
  }

  const liq = claim.liquidacion_oficial;
  if (!liq) {
    return [];
  }

  const budgetItems = claim.presupuestos[0]?.items ?? [];

  return liq.desglose_auditoria_json.map((raw) => {
    const pieceCode = String(
      raw.codigo_pieza ?? "PIEZA_PARAGOLPES_DEL",
    ) as PieceCode;
    const status = String(
      raw.status ?? "OBJECION_AUTOMATICA_BAREMO",
    ) as ItemAuditStatus;
    const isExcluded =
      status === "EXCLUIDO_PREEXISTENCIA" ||
      status === "RECHAZADO_PIEZA_INTACTA";

    const bItem = budgetItems.find((b) => b.codigo_pieza === pieceCode);
    const det = detections.find((d) => d.codigo_pieza === pieceCode);

    const displayName =
      typeof raw.display_name === "string"
        ? raw.display_name
        : PIECE_LABELS[pieceCode] ?? pieceCode;

    const tallerSummary = bItem
      ? bItem.descripcion_taller
      : "Partida presupuestada por taller";

    let cesviSummary =
      typeof raw.nota === "string" && raw.nota
        ? raw.nota
        : "Homologación contra baremo CESVI";
    if (!raw.nota) {
      if (status === "RECHAZADO_PIEZA_INTACTA") {
        cesviSummary = "Pieza sin daño observable en evidencia fotográfica";
      } else if (status === "EXCLUIDO_PREEXISTENCIA") {
        cesviSummary = "Excluida: daño ya registrado en inspección previa";
      } else if (det) {
        cesviSummary = `Baremo CESVI: ${ACTION_LABELS[det.accion_tecnica_prescrita]}`;
      }
    }

    return {
      codigo_pieza: pieceCode,
      display_name: displayName,
      status,
      tallerSummary,
      cesviSummary,
      aiSeverityLabel: det ? SEVERITY_LABELS[det.severidad_fisica] : null,
      dotColor: getDotColor(pieceCode),
      cotizado_ars: String(
        raw.cotizado_ars ?? bItem?.subtotal_item_cotizado ?? "0.00",
      ),
      homologado_ars: String(raw.homologado_ars ?? "0.00"),
      numero_parte_oem:
        typeof raw.numero_parte_oem === "string" ? raw.numero_parte_oem : null,
      ajuste_manual_aplicado: Boolean(raw.ajuste_manual_aplicado),
      horas_chapa_baremo: String(raw.horas_chapa_baremo ?? "0.00"),
      panos_pintura_baremo: String(raw.panos_pintura_baremo ?? "0.00"),
      costo_repuesto_oem_ars: String(raw.costo_repuesto_oem_ars ?? "0.00"),
      editable: !isExcluded,
    };
  });
}

export function CesviAuditPanel({
  claim,
  userRole,
  liveSettlement,
  selectedPieceCode,
  clearFraudRequestNonce = 0,
  rejectFraudRequestNonce = 0,
  onSelectPiece,
  onSettlementUpdated,
  onBudgetSupplementCreated,
}: CesviAuditPanelProps) {
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [statusFeedback, setStatusFeedback] = useState<string | null>(null);

  const [adjustModalOpen, setAdjustModalOpen] = useState(false);
  const [adjustPiece, setAdjustPiece] = useState<PieceCode>(
    "PIEZA_GUARDABARROS_DEL_IZQ",
  );
  const [adjustHours, setAdjustHours] = useState("4.00");
  const [adjustPanos, setAdjustPanos] = useState("1.00");
  const [adjustOem, setAdjustOem] = useState("0.00");
  const [adjustExclude, setAdjustExclude] = useState(false);
  const [adjustMotivo, setAdjustMotivo] = useState("");
  const [adjustLocalError, setAdjustLocalError] = useState<string | null>(null);

  const [signOffDialogDecision, setSignOffDialogDecision] =
    useState<SignOffDecision | null>(null);
  const [signOffMotivo, setSignOffMotivo] = useState("");
  const [signOffWorkshopCode, setSignOffWorkshopCode] = useState("TAL-CABA-01");
  const [signOffLocalError, setSignOffLocalError] = useState<string | null>(
    null,
  );

  const [clearFraudModalOpen, setClearFraudModalOpen] = useState(false);
  const [clearFraudMotivo, setClearFraudMotivo] = useState("");
  const [clearFraudLocalError, setClearFraudLocalError] = useState<
    string | null
  >(null);

  const [rejectFraudModalOpen, setRejectFraudModalOpen] = useState(false);
  const [rejectFraudMotivo, setRejectFraudMotivo] = useState("");
  const [rejectFraudLocalError, setRejectFraudLocalError] = useState<
    string | null
  >(null);

  const [supplementModalOpen, setSupplementModalOpen] = useState(false);
  const [workshops, setWorkshops] = useState<WorkshopOptionResponse[]>([]);
  const [supTallerNombre, setSupTallerNombre] = useState("");
  const [supNumero, setSupNumero] = useState("");
  const [supObservaciones, setSupObservaciones] = useState("");
  const [supItems, setSupItems] = useState<BudgetItemCreateRequest[]>([]);
  const [supLocalError, setSupLocalError] = useState<string | null>(null);

  const adjustDialogRef = useRef<HTMLDialogElement | null>(null);
  const signOffDialogRef = useRef<HTMLDialogElement | null>(null);
  const clearFraudDialogRef = useRef<HTMLDialogElement | null>(null);
  const rejectFraudDialogRef = useRef<HTMLDialogElement | null>(null);
  const supplementDialogRef = useRef<HTMLDialogElement | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listWorkshops(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setWorkshops(res.data.items);
        }
      })
      .catch(() => {});

    return () => {
      controller.abort();
      controllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    const dialog = adjustDialogRef.current;
    if (!dialog) {
      return;
    }
    if (adjustModalOpen && !dialog.open) {
      dialog.showModal();
    } else if (!adjustModalOpen && dialog.open) {
      dialog.close();
    }
  }, [adjustModalOpen]);

  useEffect(() => {
    const dialog = signOffDialogRef.current;
    if (!dialog) {
      return;
    }
    if (signOffDialogDecision && !dialog.open) {
      dialog.showModal();
    } else if (!signOffDialogDecision && dialog.open) {
      dialog.close();
    }
  }, [signOffDialogDecision]);

  useEffect(() => {
    const dialog = clearFraudDialogRef.current;
    if (!dialog) {
      return;
    }
    if (clearFraudModalOpen && !dialog.open) {
      dialog.showModal();
    } else if (!clearFraudModalOpen && dialog.open) {
      dialog.close();
    }
  }, [clearFraudModalOpen]);

  useEffect(() => {
    const dialog = rejectFraudDialogRef.current;
    if (!dialog) {
      return;
    }
    if (rejectFraudModalOpen && !dialog.open) {
      dialog.showModal();
    } else if (!rejectFraudModalOpen && dialog.open) {
      dialog.close();
    }
  }, [rejectFraudModalOpen]);

  useEffect(() => {
    const dialog = supplementDialogRef.current;
    if (!dialog) {
      return;
    }
    if (supplementModalOpen && !dialog.open) {
      dialog.showModal();
    } else if (!supplementModalOpen && dialog.open) {
      dialog.close();
    }
  }, [supplementModalOpen]);

  useEffect(() => {
    if (clearFraudRequestNonce > 0) {
      setClearFraudMotivo("");
      setClearFraudLocalError(null);
      setClearFraudModalOpen(true);
    }
  }, [clearFraudRequestNonce]);

  useEffect(() => {
    if (rejectFraudRequestNonce > 0) {
      setRejectFraudMotivo("");
      setRejectFraudLocalError(null);
      setRejectFraudModalOpen(true);
    }
  }, [rejectFraudRequestNonce]);

  const liq = liveSettlement ?? claim.liquidacion_oficial;
  const liqStatus = liveSettlement
    ? liveSettlement.estado_liquidacion
    : (claim.liquidacion_oficial?.estado ?? null);
  const displayLines = useMemo(
    () => buildDisplayLines(claim, liveSettlement),
    [claim, liveSettlement],
  );
  const editableLines = useMemo(
    () => displayLines.filter((line) => line.editable),
    [displayLines],
  );

  const totalPresup = parseDecimalDisplay(liq?.total_presupuesto_taller, 0);
  const totalAhorro = parseDecimalDisplay(liq?.ahorro_sobreprecio_detectado, 0);
  const ahorroPct =
    totalPresup > 0 ? Math.round((totalAhorro / totalPresup) * 100) : 0;

  const ratioDt = parseDecimalDisplay(liq?.ratio_destruccion_total_pct, 0);
  const ratioBarWidth = Math.min(100, Math.max(0, ratioDt));

  const isPeritoOrFraude =
    userRole === "PERITO_AUDITOR" || userRole === "GERENTE_ANTIFRAUDE";
  const isFinalized =
    liqStatus === "APROBADA_OFICIAL" ||
    liqStatus === "RECHAZADA" ||
    claim.estado === "LIQUIDADO_OFICIAL" ||
    claim.estado === "RECHAZADO";
  const isBlockedByFraud =
    Boolean(liq?.bloqueada_por_fraude) || claim.flag_sospecha_fraude;
  const isLiqBlockedView = isBlockedByFraud && !isFinalized;
  const effectiveLiqStatus: LiquidacionEstado | null = isLiqBlockedView
    ? "BLOQUEADA_ANTIFRAUDE"
    : liqStatus;
  const liqStatusBadgeClass =
    effectiveLiqStatus === "BLOQUEADA_ANTIFRAUDE" ||
    effectiveLiqStatus === "RECHAZADA"
      ? "border border-rose-500/40 bg-rose-500/20 text-rose-200"
      : effectiveLiqStatus === "DESTRUCCION_TOTAL"
        ? "border border-orange-500/40 bg-orange-500/20 text-orange-200"
        : effectiveLiqStatus === "PENDIENTE_SIGN_OFF"
          ? "border border-amber-500/30 bg-amber-500/15 text-amber-200"
          : effectiveLiqStatus === "APROBADA_OFICIAL"
            ? "border border-emerald-500/30 bg-emerald-500/15 text-emerald-300"
            : "border border-slate-700 bg-slate-800 text-slate-300";

  const canClearFraud =
    userRole === "GERENTE_ANTIFRAUDE" &&
    isBlockedByFraud &&
    !isFinalized &&
    !isBusy;

  const canRejectFraud =
    userRole === "GERENTE_ANTIFRAUDE" &&
    isBlockedByFraud &&
    !isFinalized &&
    !isBusy;

  const canAddSupplement =
    (userRole === "TALLER" ||
      userRole === "PERITO_AUDITOR" ||
      userRole === "GERENTE_ANTIFRAUDE") &&
    !isFinalized &&
    !isBlockedByFraud &&
    claim.estado !== "DESTRUCCION_TOTAL" &&
    !isBusy;

  const canDownloadPdf =
    !isBusy &&
    Boolean(liq) &&
    (isPeritoOrFraude ||
      (userRole === "TALLER" && liqStatus === "APROBADA_OFICIAL"));

  const handleDownloadPdf = async () => {
    if (!canDownloadPdf) {
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setError(null);
    setStatusFeedback(null);

    const safeNumber = claim.numero_siniestro.replace(/[^A-Za-z0-9_-]+/g, "_");
    const fallbackName =
      userRole === "TALLER"
        ? `orden_reparacion_${safeNumber}.pdf`
        : `dictamen_pericial_${safeNumber}.pdf`;

    try {
      const { blob, filename } = await downloadSettlementPdf(
        claim.id,
        fallbackName,
        controller.signal,
      );
      if (controllerRef.current === controller) {
        const objectUrl = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = objectUrl;
        anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
        setStatusFeedback(
          userRole === "TALLER"
            ? `Orden oficial descargada (${filename}).`
            : `Dictamen pericial descargado (${filename}).`,
        );
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError("No se pudo descargar el PDF oficial."),
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };
    !isFinalized &&
    !isBlockedByFraud &&
    claim.estado !== "DESTRUCCION_TOTAL" &&
    !isBusy;

  const openSupplementModal = () => {
    const baseBudget = claim.presupuestos[0];
    setSupTallerNombre(
      baseBudget?.taller_nombre ??
        claim.taller_origen_nombre ??
        workshops[0]?.nombre_completo ??
        "Taller Homologado Central",
    );
    setSupNumero(
      `${baseBudget?.numero_presupuesto ?? "PRE-2026"}-AMP${claim.presupuestos.length + 1}`,
    );
    setSupObservaciones(
      claim.flag_requiere_fosa_mecanica
        ? "Ampliación por hallazgo oculto al desarmar en fosa mecánica (EXC-06)."
        : "",
    );
    setSupItems(
      baseBudget && baseBudget.items.length > 0
        ? baseBudget.items.map((item) => ({
            codigo_pieza: item.codigo_pieza,
            descripcion_taller: item.descripcion_taller,
            accion_cotizada: item.accion_cotizada,
            horas_chapa_cotizadas: item.horas_chapa_cotizadas,
            panos_pintura_cotizados: item.panos_pintura_cotizados,
            costo_repuesto_cotizado: item.costo_repuesto_cotizado,
            costo_mano_obra_cotizado: item.costo_mano_obra_cotizado,
            subtotal_item_cotizado: item.subtotal_item_cotizado,
          }))
        : [
            {
              codigo_pieza: "PIEZA_PARAGOLPES_DEL",
              descripcion_taller: "Ampliación de reparación al desarmar",
              accion_cotizada: "REPARAR_Y_PINTAR",
              horas_chapa_cotizadas: "2.00",
              panos_pintura_cotizados: "1.00",
              costo_repuesto_cotizado: "0.00",
              costo_mano_obra_cotizado: "180000.00",
              subtotal_item_cotizado: "180000.00",
            },
          ],
    );
    setSupLocalError(null);
    setSupplementModalOpen(true);
  };

  const handleSubmitSupplement = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!supTallerNombre.trim() || !supNumero.trim() || supItems.length === 0) {
      setSupLocalError(
        "Completá taller, número de ampliación y al menos un ítem válido.",
      );
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setSupLocalError(null);
    setError(null);

    try {
      const res = await createClaimBudgetSupplement(
        claim.id,
        {
          taller_nombre: supTallerNombre.trim(),
          numero_presupuesto: supNumero.trim(),
          moneda: "ARS",
          observaciones_taller: supObservaciones.trim() || null,
          items: supItems,
        },
        controller.signal,
      );
      if (controllerRef.current === controller) {
        setSupplementModalOpen(false);
        setStatusFeedback(
          `Ampliación ${res.data.numero_presupuesto} registrada (${formatArs(res.data.total_presupuestado, { decimals: 0 })}).`,
        );
        onBudgetSupplementCreated?.();
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setSupLocalError(
          err instanceof ApiClientError
            ? err.message
            : "No se pudo registrar la ampliación del presupuesto.",
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };

  const handleSubmitClearFraud = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleanedMotivo = clearFraudMotivo.trim();
    if (cleanedMotivo.length < 20) {
      setClearFraudLocalError(
        "Ingresá una justificación antifraude detallada de al menos 20 caracteres.",
      );
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setClearFraudLocalError(null);
    setError(null);

    try {
      const res = await clearClaimFraudBlock(
        claim.id,
        { motivo: cleanedMotivo },
        controller.signal,
      );
      if (controllerRef.current === controller) {
        onSettlementUpdated(res.data);
        setClearFraudModalOpen(false);
        setStatusFeedback(
          "Falso positivo desestimado y liquidación CESVI recalculada.",
        );
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setClearFraudLocalError(
          err instanceof ApiClientError
            ? err.message
            : "No se pudo desestimar el bloqueo antifraude.",
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };

  const handleSubmitRejectFraud = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleanedMotivo = rejectFraudMotivo.trim();
    if (cleanedMotivo.length < 20) {
      setRejectFraudLocalError(
        "Ingresá un motivo detallado de rechazo por fraude de al menos 20 caracteres.",
      );
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setRejectFraudLocalError(null);
    setError(null);

    try {
      const res = await rejectClaimFraud(
        claim.id,
        { motivo: cleanedMotivo },
        controller.signal,
      );
      if (controllerRef.current === controller) {
        onSettlementUpdated(res.data);
        setRejectFraudModalOpen(false);
        setStatusFeedback(
          "Fraude confirmado y siniestro rechazado definitivamente en $0,00.",
        );
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setRejectFraudLocalError(
          err instanceof ApiClientError
            ? err.message
            : "No se pudo confirmar el rechazo por fraude.",
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };

  const canCalculate = isPeritoOrFraude && !isFinalized && !isBusy;
  const canAdjust =
    isPeritoOrFraude &&
    Boolean(liq) &&
    !isFinalized &&
    !isBlockedByFraud &&
    editableLines.length > 0 &&
    !isBusy;
  const canApprove =
    isPeritoOrFraude &&
    Boolean(liq) &&
    !isFinalized &&
    !isBlockedByFraud &&
    !isBusy;
  const canReject =
    isPeritoOrFraude &&
    Boolean(liq) &&
    !isFinalized &&
    (!isBlockedByFraud || userRole === "GERENTE_ANTIFRAUDE") &&
    !isBusy;

  const handleCalculate = async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setError(null);
    setStatusFeedback(null);

    try {
      const res = await calculateClaimSettlement(claim.id, {}, controller.signal);
      if (controllerRef.current === controller) {
        onSettlementUpdated(res.data);
        setStatusFeedback("Liquidación recalculada contra baremo oficial CESVI.");
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError("No se pudo calcular la liquidación CESVI."),
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };

  const openAdjustModalForPiece = (pieceOverride?: PieceCode) => {
    const targetPiece = pieceOverride ?? selectedPieceCode;
    const defaultLine =
      editableLines.find((l) => l.codigo_pieza === targetPiece) ??
      editableLines[0];
    if (defaultLine) {
      setAdjustPiece(defaultLine.codigo_pieza);
      setAdjustHours(defaultLine.horas_chapa_baremo);
      setAdjustPanos(defaultLine.panos_pintura_baremo);
      setAdjustOem(defaultLine.costo_repuesto_oem_ars);
    }
    setAdjustExclude(false);
    setAdjustMotivo("");
    setAdjustLocalError(null);
    setAdjustModalOpen(true);
  };

  const handlePieceSelectInModal = (piece: PieceCode) => {
    setAdjustPiece(piece);
    const match = editableLines.find((l) => l.codigo_pieza === piece);
    if (match) {
      setAdjustHours(match.horas_chapa_baremo);
      setAdjustPanos(match.panos_pintura_baremo);
      setAdjustOem(match.costo_repuesto_oem_ars);
    }
  };

  const handleSubmitAdjust = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (adjustMotivo.trim().length < 5) {
      setAdjustLocalError(
        "Ingresá un motivo técnico de al menos 5 caracteres.",
      );
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setAdjustLocalError(null);
    setError(null);

    const payload: SettlementAdjustRequest = {
      motivo: adjustMotivo.trim(),
      ajustes: [
        {
          codigo_pieza: adjustPiece,
          horas_chapa_baremo: adjustExclude ? null : adjustHours.trim() || "0.00",
          panos_pintura_baremo: adjustExclude ? null : adjustPanos.trim() || "0.00",
          costo_repuesto_oem_ars: adjustExclude ? null : adjustOem.trim() || "0.00",
          excluir_item: adjustExclude,
          nota_ajuste: adjustMotivo.trim(),
        },
      ],
    };

    try {
      const res = await adjustClaimSettlement(claim.id, payload, controller.signal);
      if (controllerRef.current === controller) {
        onSettlementUpdated(res.data);
        setAdjustModalOpen(false);
        setStatusFeedback("Ajuste manual registrado en el historial de auditoría.");
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setAdjustLocalError(
          err instanceof ApiClientError
            ? err.message
            : "Error al guardar el ajuste manual.",
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };

  const handleSubmitSignOff = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!signOffDialogDecision) {
      return;
    }
    if (
      signOffDialogDecision === "RECHAZAR" &&
      signOffMotivo.trim().length < 5
    ) {
      setSignOffLocalError(
        "Informá un motivo de al menos 5 caracteres para rechazar el presupuesto.",
      );
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsBusy(true);
    setSignOffLocalError(null);
    setError(null);

    try {
      const res = await signOffClaimSettlement(
        claim.id,
        {
          decision: signOffDialogDecision,
          motivo: signOffMotivo.trim() || null,
          codigo_taller_asignado:
            signOffDialogDecision === "APROBAR"
              ? signOffWorkshopCode.trim() || null
              : null,
        },
        controller.signal,
      );
      if (controllerRef.current === controller) {
        onSettlementUpdated(res.data);
        setSignOffDialogDecision(null);
        setStatusFeedback(
          `Resolución registrada (${LIQUIDATION_STATUS_LABELS[res.data.estado_liquidacion]}).`,
        );
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setSignOffLocalError(
          err instanceof ApiClientError
            ? err.message
            : "No se pudo completar el cierre.",
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsBusy(false);
        controllerRef.current = null;
      }
    }
  };

  const approveDecision: SignOffDecision = liq?.es_destruccion_total
    ? "CONFIRMAR_DESTRUCCION_TOTAL"
    : "APROBAR";

  return (
    <section
      aria-labelledby="cesvi-audit-heading"
      className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2
          id="cesvi-audit-heading"
          className="text-xs font-semibold uppercase tracking-wider text-slate-200"
        >
          Auditoría CESVI
        </h2>

        <div className="flex flex-wrap items-center gap-2">
          {(userRole === "TALLER" ||
            userRole === "PERITO_AUDITOR" ||
            userRole === "GERENTE_ANTIFRAUDE") &&
          !isFinalized &&
          !isBlockedByFraud &&
          claim.estado !== "DESTRUCCION_TOTAL" ? (
            <button
              type="button"
              disabled={!canAddSupplement}
              onClick={openSupplementModal}
              className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 text-xs font-medium text-amber-200 transition-colors hover:bg-amber-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cargar ampliación</span>
            </button>
          ) : null}

          {isPeritoOrFraude ? (
            <button
              type="button"
              disabled={!canCalculate}
              onClick={() => void handleCalculate()}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Calculator className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{liq ? "Recalcular" : "Calcular Baremo"}</span>
            </button>
          ) : null}

          {canDownloadPdf ? (
            <button
              type="button"
              onClick={() => void handleDownloadPdf()}
              className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-emerald-500/45 bg-emerald-500/15 px-3 text-xs font-medium text-emerald-200 transition-colors hover:bg-emerald-500/25"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                {userRole === "TALLER"
                  ? "Orden de reparación PDF"
                  : "Dictamen PDF"}
              </span>
            </button>
          ) : null}

          {isBusy ? (
            <button
              type="button"
              onClick={() => controllerRef.current?.abort()}
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 text-xs font-medium text-rose-200"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Cancelar</span>
            </button>
          ) : null}
        </div>
      </div>

      {error ? (
        <ErrorAlert error={error} onDismiss={() => setError(null)} />
      ) : null}

      {statusFeedback ? (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200"
        >
          <CheckCircle2
            className="h-4 w-4 shrink-0 text-emerald-400"
            aria-hidden="true"
          />
          <span>{statusFeedback}</span>
        </div>
      ) : null}

      {userRole === "TALLER" ? (
        <div
          aria-label="Resolución del expediente para taller"
          className={`rounded-xl border p-3.5 text-xs space-y-1.5 ${
            claim.estado === "LIQUIDADO_OFICIAL" && liqStatus === "APROBADA_OFICIAL"
              ? "border-emerald-500/45 bg-emerald-950/25 text-emerald-100"
              : claim.estado === "RECHAZADO"
                ? "border-rose-500/45 bg-rose-950/25 text-rose-100"
                : claim.flag_destruccion_total || liq?.es_destruccion_total
                  ? "border-orange-500/45 bg-orange-950/25 text-orange-100"
                  : "border-sky-500/35 bg-sky-950/20 text-sky-100"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold">
              Estado de resolución:{" "}
              {claim.estado === "LIQUIDADO_OFICIAL" && liqStatus === "APROBADA_OFICIAL"
                ? LIQUIDATION_STATUS_LABELS[liqStatus]
                : claim.estado === "RECHAZADO"
                  ? CLAIM_STATUS_LABELS.RECHAZADO
                  : claim.estado === "PENDIENTE_AUDITORIA_HUMANA"
                    ? "En revisión técnica"
                    : CLAIM_STATUS_LABELS[claim.estado]}
            </span>
            {liq?.aprobado_en ? (
              <span className="font-mono text-[11px] opacity-85">
                Cerrado el {formatDateTimeAr(liq.aprobado_en)}
              </span>
            ) : null}
          </div>
          <p className="text-[11px] opacity-90">
            {claim.estado === "LIQUIDADO_OFICIAL" &&
            liqStatus === "APROBADA_OFICIAL" &&
            liq
              ? `Liquidación aprobada por la aseguradora. Neto autorizado según baremo CESVI: ${formatArs(liq.monto_a_indemnizar_neto)} (franquicia aplicada: ${formatArs(liq.monto_franquicia_aplicada)}).`
              : claim.estado === "RECHAZADO"
                ? "El expediente fue rechazado por la aseguradora. Consultá las observaciones y podés comunicarte con la compañía."
                : claim.flag_destruccion_total || liq?.es_destruccion_total
                  ? "Daño superior al 80% de la suma asegurada: el caso tramita como Destrucción Total."
                  : "El expediente continúa en revisión técnica. Si descubrís daños ocultos al desarmar podés cargar una ampliación de presupuesto."}
          </p>
        </div>
      ) : null}

      {claim.presupuestos.length > 0 ? (
        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-3 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
              {claim.presupuestos.length > 1
                ? `Comparativa de versiones de presupuesto (${claim.presupuestos.length})`
                : "Presupuesto vigente recibido"}
            </span>
            {claim.flag_requiere_fosa_mecanica ? (
              <span className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                <Wrench className="h-3 w-3" aria-hidden="true" />
                <span>EXC-06 · Fosa mecánica / desarme</span>
              </span>
            ) : null}
          </div>
          <ul className="divide-y divide-slate-800/80 text-xs">
            {claim.presupuestos.map((presup, idx) => {
              const versionNum = claim.presupuestos.length - idx;
              const initialBudget =
                claim.presupuestos[claim.presupuestos.length - 1];
              const delta =
                parseDecimalDisplay(presup.total_presupuestado, 0) -
                parseDecimalDisplay(initialBudget.total_presupuestado, 0);
              return (
                <li
                  key={presup.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-1.5"
                >
                  <div className="min-w-0">
                    <span className="font-mono font-semibold text-sky-300">
                      v{versionNum} · {presup.numero_presupuesto}
                    </span>{" "}
                    {idx === 0 ? (
                      <span className="ml-1 rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-200">
                        Vigente
                      </span>
                    ) : null}
                    <p className="truncate text-[11px] text-slate-400">
                      {presup.taller_nombre} · {presup.items.length} ítem(s)
                      {presup.observaciones_taller
                        ? ` · ${presup.observaciones_taller}`
                        : ""}
                    </p>
                  </div>
                  <div className="shrink-0 text-right font-mono tabular-nums">
                    <span className="font-semibold text-slate-100">
                      {formatArs(presup.total_presupuestado, { decimals: 0 })}
                    </span>
                    {claim.presupuestos.length > 1 && idx < claim.presupuestos.length - 1 ? (
                      <p
                        className={`text-[10px] ${
                          delta >= 0 ? "text-amber-300" : "text-emerald-300"
                        }`}
                      >
                        {delta >= 0 ? "+" : ""}
                        {formatArs(String(delta), { decimals: 0 })} vs v1
                      </p>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      {/* 3 KPIs compactos + desglose CESVI (ocultos para TALLER hasta liquidación oficial aprobada) */}
      {userRole !== "TALLER" || liq ? (
        <>
          <div className="grid grid-cols-3 gap-2.5">
        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3">
          <p className="text-[11px] font-medium text-slate-400">Taller</p>
          <p
            data-testid="kpi-presupuesto-taller"
            className="mt-0.5 text-base font-bold tabular-nums text-white sm:text-lg"
          >
            {liq
              ? formatArs(liq.total_presupuesto_taller, { decimals: 0 })
              : formatArs(claim.presupuestos[0]?.total_presupuestado, {
                  decimals: 0,
                })}
          </p>
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3">
          <p className="text-[11px] font-medium text-slate-400">Baremo CESVI</p>
          <p
            data-testid="kpi-baremo-cesvi"
            className="mt-0.5 text-base font-bold tabular-nums text-sky-300 sm:text-lg"
          >
            {liq ? formatArs(liq.total_baremo_cesvi, { decimals: 0 }) : "—"}
          </p>
        </article>

        <article className="rounded-xl border border-rose-500/45 bg-rose-950/25 p-3">
          <p className="text-[11px] font-medium text-rose-300">Sobreprecio</p>
          <p
            data-testid="kpi-sobreprecio"
            className="mt-0.5 text-base font-bold tabular-nums text-rose-300 sm:text-lg"
          >
            {liq
              ? `- ${formatArs(liq.ahorro_sobreprecio_detectado, { decimals: 0 }).replace("- ", "")} (${ahorroPct}%)`
              : "—"}
          </p>
        </article>
      </div>

      {/* Lista unificada de piezas (filas compactas expandibles, sincronizadas con el visor) */}
      <div className="space-y-1.5">
        {displayLines.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-4 text-xs text-slate-400">
            Presioná <strong>Calcular Baremo</strong> para generar la auditoría
            pieza por pieza.
          </div>
        ) : (
          displayLines.map((line, index) => {
            const isSelected = selectedPieceCode === line.codigo_pieza;
            const cotizadoNum = parseDecimalDisplay(line.cotizado_ars, 0);
            const homologadoNum = parseDecimalDisplay(line.homologado_ars, 0);
            const differs = Math.abs(cotizadoNum - homologadoNum) > 0.01;

            return (
              <div
                key={`${line.codigo_pieza}-${index}`}
                className={`rounded-xl border transition-colors ${
                  isSelected
                    ? "border-sky-500/60 bg-sky-950/20"
                    : "border-slate-800 bg-[#0b1120] hover:border-slate-700"
                }`}
              >
                <button
                  type="button"
                  aria-expanded={isSelected}
                  onClick={() =>
                    onSelectPiece(isSelected ? null : line.codigo_pieza)
                  }
                  className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ backgroundColor: line.dotColor }}
                      aria-hidden="true"
                    />
                    <span className="truncate text-xs font-semibold text-white">
                      {line.display_name}
                    </span>
                    <span
                      className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getAuditBadgeClass(
                        line.status,
                      )}`}
                    >
                      {SHORT_AUDIT_STATUS[line.status]}
                    </span>
                    {line.ajuste_manual_aplicado ? (
                      <span className="hidden rounded border border-sky-500/40 bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300 sm:inline">
                        Ajustada
                      </span>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 items-center gap-2.5 font-mono text-xs tabular-nums">
                    {differs ? (
                      <span className="hidden text-[11px] text-slate-500 line-through sm:inline">
                        {formatArs(line.cotizado_ars, { decimals: 0 })}
                      </span>
                    ) : null}
                    <span className="font-semibold text-emerald-300">
                      {formatArs(line.homologado_ars, { decimals: 0 })}
                    </span>
                    {isSelected ? (
                      <ChevronDown
                        className="h-3.5 w-3.5 text-sky-400"
                        aria-hidden="true"
                      />
                    ) : (
                      <ChevronRight
                        className="h-3.5 w-3.5 text-slate-500"
                        aria-hidden="true"
                      />
                    )}
                  </div>
                </button>

                {isSelected ? (
                  <div className="border-t border-slate-800/80 px-3 py-2.5 text-xs space-y-1.5">
                    {line.aiSeverityLabel ? (
                      <p className="text-slate-400">
                        Daño observado:{" "}
                        <span className="text-slate-200">{line.aiSeverityLabel}</span>
                      </p>
                    ) : null}
                    <div className="flex items-start justify-between gap-2 text-slate-300">
                      <span>Taller: {line.tallerSummary}</span>
                      <span className="shrink-0 font-mono tabular-nums text-slate-200">
                        {formatArs(line.cotizado_ars)}
                      </span>
                    </div>
                    <div className="flex items-start justify-between gap-2 text-emerald-300">
                      <span>CESVI: {line.cesviSummary}</span>
                      <span className="shrink-0 font-mono font-semibold tabular-nums">
                        {formatArs(line.homologado_ars)}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      <span className="text-[11px] text-slate-400">
                        {line.horas_chapa_baremo}h chapa · {line.panos_pintura_baremo}{" "}
                        paños
                        {line.numero_parte_oem
                          ? ` · Repuesto OEM ${line.numero_parte_oem}`
                          : ""}
                      </span>

                      {canAdjust && line.editable ? (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            openAdjustModalForPiece(line.codigo_pieza);
                          }}
                          className="inline-flex items-center gap-1 text-[11px] font-semibold text-sky-300 hover:text-sky-200"
                        >
                          <Edit3 className="h-3 w-3" aria-hidden="true" />
                          <span>Ajustar esta pieza</span>
                        </button>
                      ) : null}
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })
        )}
          </div>
        </>
      ) : null}

      {/* Liquidación Final compacta */}
      {liq ? (
        <div
          className={`rounded-xl border p-3.5 space-y-2.5 ${
            isLiqBlockedView
              ? "border-rose-500/40 bg-rose-950/15"
              : "border-sky-500/40 bg-sky-950/20"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <h3
              className={`text-xs font-bold uppercase tracking-wider ${
                isLiqBlockedView ? "text-rose-300" : "text-sky-300"
              }`}
            >
              Liquidación final
            </h3>
            <span
              className={`rounded px-2 py-0.5 text-[10px] font-bold ${liqStatusBadgeClass}`}
            >
              {effectiveLiqStatus
                ? LIQUIDATION_STATUS_LABELS[effectiveLiqStatus]
                : "—"}
            </span>
          </div>

          <dl className="space-y-1 text-xs">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-slate-300">Total homologado CESVI</dt>
              <dd className="font-mono font-medium tabular-nums text-slate-100">
                {formatArs(liq.total_baremo_cesvi)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-rose-300">
                Franquicia ({claim.poliza.tipo_franquicia})
              </dt>
              <dd className="font-mono font-medium tabular-nums text-rose-300">
                - {formatArs(liq.monto_franquicia_aplicada)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 border-t border-slate-700/80 pt-2">
              <dt className="text-sm font-bold text-white">
                Neto a indemnizar
              </dt>
              <dd
                data-testid="kpi-neto-indemnizar"
                className="font-mono text-lg font-bold tabular-nums text-emerald-300"
              >
                {formatArs(liq.monto_a_indemnizar_neto)}
              </dd>
            </div>
          </dl>

          <div className="space-y-1 pt-0.5">
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <span className="text-slate-400">
                Ratio Destrucción Total (umbral 80%):{" "}
                <strong className="font-mono text-slate-200">
                  {liq.ratio_destruccion_total_pct}%
                </strong>
              </span>
              <span
                className={`font-semibold ${
                  liq.es_destruccion_total ? "text-orange-300" : "text-emerald-300"
                }`}
              >
                {liq.es_destruccion_total ? "Destrucción total" : "Reparable"}
              </span>
            </div>
            <div className="relative h-2 w-full overflow-hidden rounded-full bg-slate-900">
              <div
                className={`h-full rounded-full ${
                  liq.es_destruccion_total ? "bg-orange-500" : "bg-sky-400"
                }`}
                style={{ width: `${ratioBarWidth}%` }}
              />
              <span
                title="Umbral 80%"
                className="absolute top-0 h-full w-0.5 bg-amber-300"
                style={{ left: "80%" }}
              />
            </div>
          </div>
        </div>
      ) : null}

      {isBlockedByFraud && userRole !== "TALLER" ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-rose-500/50 bg-rose-950/35 p-3 text-xs text-rose-100"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert
              className="mt-0.5 h-4 w-4 shrink-0 text-rose-400"
              aria-hidden="true"
            />
            <span>
              Orden de pago bloqueada por alerta de fraude.{" "}
              <strong>Gerencia Antifraude</strong> puede confirmar el fraude y
              rechazar el expediente, o desestimar la alerta si se trata de un
              falso positivo.
            </span>
          </div>

          {canClearFraud || canRejectFraud ? (
            <div className="flex flex-wrap items-center gap-2">
              {canClearFraud ? (
                <button
                  type="button"
                  onClick={() => {
                    setClearFraudMotivo("");
                    setClearFraudLocalError(null);
                    setClearFraudModalOpen(true);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/55 bg-amber-500/20 px-3 py-1.5 text-xs font-semibold text-amber-100 transition-colors hover:bg-amber-500/30"
                >
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Desestimar falso positivo</span>
                </button>
              ) : null}

              {canRejectFraud ? (
                <button
                  type="button"
                  onClick={() => {
                    setRejectFraudMotivo("");
                    setRejectFraudLocalError(null);
                    setRejectFraudModalOpen(true);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/60 bg-rose-500/20 px-3 py-1.5 text-xs font-semibold text-rose-100 transition-colors hover:bg-rose-500/30"
                >
                  <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Confirmar fraude y rechazar</span>
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {isFinalized && liq ? (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/20 p-3 text-xs text-emerald-100 space-y-1">
          <div className="flex items-center gap-2 font-semibold text-emerald-200">
            <FileCheck className="h-4 w-4" aria-hidden="true" />
            <span>
              Resolución oficial registrada (
              {liqStatus ? LIQUIDATION_STATUS_LABELS[liqStatus] : "Finalizada"})
            </span>
          </div>
          <p className="text-slate-300">
            Fecha de cierre: {formatDateTimeAr(liq.aprobado_en)}
          </p>
        </div>
      ) : null}

      {/* Botonera limpia de decisión (oculta para TALLER) */}
      {isPeritoOrFraude ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!canAdjust}
              onClick={() => openAdjustModalForPiece()}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Ajustar horas</span>
            </button>

            <button
              type="button"
              disabled={!canReject}
              onClick={() => {
                setSignOffMotivo("");
                setSignOffLocalError(null);
                setSignOffDialogDecision("RECHAZAR");
              }}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-rose-500/45 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 transition-colors hover:bg-rose-500/25 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Rechazar</span>
            </button>
          </div>

          <button
            type="button"
            disabled={!canApprove}
            onClick={() => {
              setSignOffMotivo("");
              setSignOffLocalError(null);
              setSignOffWorkshopCode(
                claim.taller_codigo ?? workshops[0]?.taller_codigo ?? "",
              );
              setSignOffDialogDecision(approveDecision);
            }}
            className={`inline-flex min-h-10 items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-45 ${
              liq?.es_destruccion_total
                ? "bg-orange-500 text-slate-950 hover:bg-orange-400"
                : "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
            }`}
          >
            {liq?.es_destruccion_total ? (
              <Flame className="h-4 w-4" aria-hidden="true" />
            ) : (
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            )}
            <span>
              {liq?.es_destruccion_total
                ? `Confirmar Destrucción Total (${formatArs(liq.monto_a_indemnizar_neto, { decimals: 0 })})`
                : `Aprobar (${formatArs(liq?.monto_a_indemnizar_neto, { decimals: 0 })})`}
            </span>
          </button>
        </div>
      ) : null}

      {/* Modal Nativo <dialog>: Ajuste Manual Auditado */}
      <dialog
        ref={adjustDialogRef}
        aria-labelledby="adjust-dialog-title"
        onClose={(e) => {
          e.currentTarget.returnValue = "";
          setAdjustModalOpen(false);
        }}
      >
        <form onSubmit={handleSubmitAdjust} className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div>
              <h1
                id="adjust-dialog-title"
                className="text-base font-semibold text-white"
              >
                Ajuste manual de baremo CESVI
              </h1>
              <p className="mt-0.5 text-xs text-slate-400">
                Cada modificación queda registrada en el historial de auditoría.
              </p>
            </div>
            <button
              type="button"
              aria-label="Cerrar diálogo de ajuste"
              onClick={() => setAdjustModalOpen(false)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          {adjustLocalError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {adjustLocalError}
            </p>
          ) : null}

          <div>
            <label
              htmlFor="adjust-piece-select"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Pieza a ajustar
            </label>
            <select
              id="adjust-piece-select"
              value={adjustPiece}
              onChange={(e) =>
                handlePieceSelectInModal(e.target.value as PieceCode)
              }
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
            >
              {editableLines.map((line) => (
                <option key={line.codigo_pieza} value={line.codigo_pieza}>
                  {line.display_name} ({SHORT_AUDIT_STATUS[line.status]})
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label
                htmlFor="adjust-hours"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Horas chapa
              </label>
              <input
                id="adjust-hours"
                type="text"
                inputMode="decimal"
                disabled={adjustExclude}
                value={adjustHours}
                onChange={(e) => setAdjustHours(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-sm text-slate-100 disabled:opacity-50"
              />
            </div>

            <div>
              <label
                htmlFor="adjust-panos"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Paños pintura
              </label>
              <input
                id="adjust-panos"
                type="text"
                inputMode="decimal"
                disabled={adjustExclude}
                value={adjustPanos}
                onChange={(e) => setAdjustPanos(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-sm text-slate-100 disabled:opacity-50"
              />
            </div>

            <div>
              <label
                htmlFor="adjust-oem"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Repuesto OEM (ARS)
              </label>
              <input
                id="adjust-oem"
                type="text"
                inputMode="decimal"
                disabled={adjustExclude}
                value={adjustOem}
                onChange={(e) => setAdjustOem(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-sm text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>

          <label className="flex items-center gap-2 text-xs text-amber-200">
            <input
              type="checkbox"
              checked={adjustExclude}
              onChange={(e) => setAdjustExclude(e.target.checked)}
            />
            <span>Excluir esta pieza de la liquidación ($ 0,00)</span>
          </label>

          <div>
            <label
              htmlFor="adjust-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Motivo técnico (mín. 5 caracteres)
            </label>
            <textarea
              id="adjust-motivo"
              rows={2}
              required
              minLength={5}
              value={adjustMotivo}
              onChange={(e) => setAdjustMotivo(e.target.value)}
              placeholder="Ej.: Se autoriza 0.5h adicional por escuadre de anclaje."
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
            />
          </div>

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              autoFocus
              onClick={() => setAdjustModalOpen(false)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={isBusy}
              className="rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-50"
            >
              {isBusy ? "Guardando…" : "Guardar ajuste"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal Nativo <dialog>: Confirmación de Cierre */}
      <dialog
        ref={signOffDialogRef}
        aria-labelledby="signoff-dialog-title"
        onClose={(e) => {
          e.currentTarget.returnValue = "";
          setSignOffDialogDecision(null);
        }}
      >
        <form onSubmit={handleSubmitSignOff} className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div className="flex items-center gap-2">
              {signOffDialogDecision === "RECHAZAR" ? (
                <AlertTriangle className="h-5 w-5 text-rose-400" aria-hidden="true" />
              ) : (
                <Lock className="h-5 w-5 text-emerald-400" aria-hidden="true" />
              )}
              <h1
                id="signoff-dialog-title"
                className="text-base font-semibold text-white"
              >
                {signOffDialogDecision === "RECHAZAR"
                  ? "Confirmar rechazo de presupuesto"
                  : signOffDialogDecision === "CONFIRMAR_DESTRUCCION_TOTAL"
                    ? "Confirmar Destrucción Total (≥ 80%)"
                    : "Aprobar orden de reparación"}
              </h1>
            </div>
            <button
              type="button"
              aria-label="Cerrar confirmación"
              onClick={() => setSignOffDialogDecision(null)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <p className="text-xs text-slate-300">
            {signOffDialogDecision === "RECHAZAR"
              ? `Se cerrará la liquidación del siniestro ${claim.numero_siniestro} como rechazada y quedará registrada en el historial de auditoría.`
              : `Se emitirá la orden oficial de liquidación para ${claim.numero_siniestro} por un neto de ${formatArs(
                  liq?.monto_a_indemnizar_neto,
                )}. Esta acción es definitiva.`}
          </p>

          {signOffLocalError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {signOffLocalError}
            </p>
          ) : null}

          {signOffDialogDecision === "APROBAR" ? (
            <div>
              <label
                htmlFor="signoff-workshop"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Taller homologado asignado (opcional)
              </label>
              <select
                id="signoff-workshop"
                value={signOffWorkshopCode}
                onChange={(e) => setSignOffWorkshopCode(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
              >
                <option value="">Sin asignar</option>
                {workshops.map((w) => {
                  const code = w.taller_codigo ?? w.nombre_completo;
                  return (
                    <option key={w.id} value={code}>
                      {w.taller_codigo ? `${w.taller_codigo} · ` : ""}
                      {w.nombre_completo}
                    </option>
                  );
                })}
                {signOffWorkshopCode &&
                !workshops.some(
                  (w) =>
                    (w.taller_codigo ?? w.nombre_completo) ===
                    signOffWorkshopCode,
                ) ? (
                  <option value={signOffWorkshopCode}>
                    {signOffWorkshopCode}
                  </option>
                ) : null}
              </select>
            </div>
          ) : null}

          <div>
            <label
              htmlFor="signoff-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              {signOffDialogDecision === "RECHAZAR"
                ? "Motivo de rechazo (obligatorio, mín. 5 caracteres)"
                : "Observaciones de cierre (opcional)"}
            </label>
            <textarea
              id="signoff-motivo"
              rows={2}
              required={signOffDialogDecision === "RECHAZAR"}
              minLength={signOffDialogDecision === "RECHAZAR" ? 5 : undefined}
              value={signOffMotivo}
              onChange={(e) => setSignOffMotivo(e.target.value)}
              placeholder={
                signOffDialogDecision === "RECHAZAR"
                  ? "Indicá la causa de rechazo…"
                  : "Notas de cierre…"
              }
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
            />
          </div>

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              autoFocus
              onClick={() => setSignOffDialogDecision(null)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={isBusy}
              className={`rounded-lg px-4 py-2 text-xs font-bold disabled:opacity-50 ${
                signOffDialogDecision === "RECHAZAR"
                  ? "bg-rose-500 text-white hover:bg-rose-400"
                  : "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
              }`}
            >
              {isBusy
                ? "Registrando…"
                : signOffDialogDecision === "RECHAZAR"
                  ? "Confirmar rechazo"
                  : "Confirmar aprobación"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal Nativo <dialog>: Absolución Auditada de Falso Positivo */}
      <dialog
        ref={clearFraudDialogRef}
        aria-labelledby="clear-fraud-dialog-title"
        onClose={(e) => {
          e.currentTarget.returnValue = "";
          setClearFraudModalOpen(false);
        }}
      >
        <form onSubmit={handleSubmitClearFraud} className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div className="flex items-center gap-2">
              <ShieldCheck
                className="h-5 w-5 text-amber-400"
                aria-hidden="true"
              />
              <h1
                id="clear-fraud-dialog-title"
                className="text-base font-semibold text-white"
              >
                Desestimar alerta antifraude
              </h1>
            </div>
            <button
              type="button"
              aria-label="Cerrar diálogo de absolución"
              onClick={() => setClearFraudModalOpen(false)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <p className="text-xs text-slate-300">
            Se levantará el bloqueo operativo sobre{" "}
            <strong>{claim.numero_siniestro}</strong> y se habilitará el cálculo
            y cierre normal. La evidencia histórica quedará registrada en el
            historial de auditoría.
          </p>

          {clearFraudLocalError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {clearFraudLocalError}
            </p>
          ) : null}

          <div>
            <label
              htmlFor="clear-fraud-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Justificación de Gerencia Antifraude (mín. 20 caracteres)
            </label>
            <textarea
              id="clear-fraud-motivo"
              rows={3}
              required
              minLength={20}
              value={clearFraudMotivo}
              onChange={(e) => setClearFraudMotivo(e.target.value)}
              placeholder="Ej.: Verificada flota del mismo titular; las imágenes corresponden a dos unidades distintas con daños propios."
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
            />
          </div>

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              autoFocus
              onClick={() => setClearFraudModalOpen(false)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={isBusy}
              className="rounded-lg bg-amber-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
            >
              {isBusy ? "Procesando…" : "Confirmar y desbloquear"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal Nativo <dialog>: Confirmar Fraude y Rechazar Siniestro */}
      <dialog
        ref={rejectFraudDialogRef}
        aria-labelledby="reject-fraud-dialog-title"
        onClose={(e) => {
          e.currentTarget.returnValue = "";
          setRejectFraudModalOpen(false);
        }}
      >
        <form onSubmit={handleSubmitRejectFraud} className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div className="flex items-center gap-2">
              <ShieldAlert
                className="h-5 w-5 text-rose-400"
                aria-hidden="true"
              />
              <h1
                id="reject-fraud-dialog-title"
                className="text-base font-semibold text-white"
              >
                Confirmar fraude y rechazar siniestro
              </h1>
            </div>
            <button
              type="button"
              aria-label="Cerrar diálogo de rechazo por fraude"
              onClick={() => setRejectFraudModalOpen(false)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <p className="text-xs text-slate-300">
            Esta acción confirmará la irregularidad sobre{" "}
            <strong>{claim.numero_siniestro}</strong>, cerrará el expediente en
            estado <strong>Rechazado</strong> con indemnización y reserva{" "}
            <strong>$ 0</strong> y registrará la traza definitiva en Auditoría.
          </p>

          {rejectFraudLocalError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {rejectFraudLocalError}
            </p>
          ) : null}

          <div>
            <label
              htmlFor="reject-fraud-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Fundamento de rechazo por fraude (mín. 20 caracteres)
            </label>
            <textarea
              id="reject-fraud-motivo"
              rows={3}
              required
              minLength={20}
              value={rejectFraudMotivo}
              onChange={(e) => setRejectFraudMotivo(e.target.value)}
              placeholder="Ej.: Confirmada reutilización de evidencia fotográfica de siniestro previo liquidado; se rechaza cobertura."
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
            />
          </div>

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              autoFocus
              onClick={() => setRejectFraudModalOpen(false)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={isBusy}
              className="rounded-lg bg-rose-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-rose-400 disabled:opacity-50"
            >
              {isBusy ? "Procesando…" : "Confirmar rechazo definitivo"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal Nativo <dialog>: Ampliación de Presupuesto (6.5) */}
      <dialog
        ref={supplementDialogRef}
        aria-labelledby="supplement-dialog-title"
        onClose={(e) => {
          e.currentTarget.returnValue = "";
          setSupplementModalOpen(false);
        }}
      >
        <form onSubmit={handleSubmitSupplement} className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div>
              <h1
                id="supplement-dialog-title"
                className="text-base font-semibold text-white"
              >
                Cargar ampliación de presupuesto
              </h1>
              <p className="mt-0.5 text-xs text-slate-400">
                Registrá una nueva versión para recálculo CESVI por daños
                adicionales al desarmar (EXC-06).
              </p>
            </div>
            <button
              type="button"
              aria-label="Cerrar diálogo de ampliación"
              onClick={() => setSupplementModalOpen(false)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          {supLocalError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-500/45 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {supLocalError}
            </p>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="sup-taller"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Taller homologado
              </label>
              <select
                id="sup-taller"
                required
                value={supTallerNombre}
                onChange={(e) => setSupTallerNombre(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              >
                {workshops.map((w) => (
                  <option key={w.id} value={w.nombre_completo}>
                    {w.taller_codigo ? `${w.taller_codigo} · ` : ""}
                    {w.nombre_completo}
                  </option>
                ))}
                {supTallerNombre &&
                !workshops.some((w) => w.nombre_completo === supTallerNombre) ? (
                  <option value={supTallerNombre}>{supTallerNombre}</option>
                ) : null}
              </select>
            </div>
            <div>
              <label
                htmlFor="sup-numero"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                N° Presupuesto ampliación
              </label>
              <input
                id="sup-numero"
                type="text"
                required
                value={supNumero}
                onChange={(e) => setSupNumero(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="sup-obs"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Motivo / hallazgo técnico al desarmar
            </label>
            <input
              id="sup-obs"
              type="text"
              maxLength={2000}
              value={supObservaciones}
              onChange={(e) => setSupObservaciones(e.target.value)}
              placeholder="Ej. Daño oculto en soporte interior detectado en fosa"
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
            />
          </div>

          <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
            {supItems.map((item, idx) => (
              <div
                key={`${item.codigo_pieza}-${idx}`}
                className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-[#0b1120] p-2.5 sm:grid-cols-12"
              >
                <div className="sm:col-span-5">
                  <select
                    aria-label="Pieza"
                    value={item.codigo_pieza}
                    onChange={(e) =>
                      setSupItems((prev) =>
                        prev.map((row, i) =>
                          i === idx
                            ? {
                                ...row,
                                codigo_pieza: e.target.value as PieceCode,
                              }
                            : row,
                        ),
                      )
                    }
                    className="w-full rounded border border-slate-700 bg-[#111827] px-2 py-1.5 text-xs text-white"
                  >
                    {(Object.keys(PIECE_LABELS) as PieceCode[]).map((p) => (
                      <option key={p} value={p}>
                        {PIECE_LABELS[p]}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="sm:col-span-4">
                  <select
                    aria-label="Acción cotizada"
                    value={item.accion_cotizada}
                    onChange={(e) =>
                      setSupItems((prev) =>
                        prev.map((row, i) =>
                          i === idx
                            ? {
                                ...row,
                                accion_cotizada: e.target
                                  .value as TechnicalAction,
                              }
                            : row,
                        ),
                      )
                    }
                    className="w-full rounded border border-slate-700 bg-[#111827] px-2 py-1.5 text-xs text-white"
                  >
                    {(
                      [
                        "REPARAR_Y_PINTAR",
                        "REEMPLAZAR",
                        "PULIR_Y_ABRILLANTAR",
                      ] as TechnicalAction[]
                    ).map((act) => (
                      <option key={act} value={act}>
                        {ACTION_LABELS[act]}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex items-center gap-1 sm:col-span-3">
                  <input
                    aria-label="Subtotal ARS"
                    type="text"
                    inputMode="decimal"
                    value={item.subtotal_item_cotizado}
                    onChange={(e) =>
                      setSupItems((prev) =>
                        prev.map((row, i) =>
                          i === idx
                            ? {
                                ...row,
                                costo_mano_obra_cotizado: e.target.value,
                                subtotal_item_cotizado: e.target.value,
                              }
                            : row,
                        ),
                      )
                    }
                    className="w-full rounded border border-slate-700 bg-[#111827] px-2 py-1.5 font-mono text-xs text-white"
                  />
                  <button
                    type="button"
                    aria-label="Quitar ítem"
                    disabled={supItems.length <= 1}
                    onClick={() =>
                      setSupItems((prev) => prev.filter((_, i) => i !== idx))
                    }
                    className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded border border-slate-700 text-slate-400 hover:text-rose-300 disabled:opacity-40"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          <button
            type="button"
            onClick={() =>
              setSupItems((prev) => [
                ...prev,
                {
                  codigo_pieza: "PIEZA_CAPOT",
                  descripcion_taller: "Ítem adicional de ampliación",
                  accion_cotizada: "REPARAR_Y_PINTAR",
                  horas_chapa_cotizadas: "2.00",
                  panos_pintura_cotizados: "1.00",
                  costo_repuesto_cotizado: "0.00",
                  costo_mano_obra_cotizado: "150000.00",
                  subtotal_item_cotizado: "150000.00",
                },
              ])
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Agregar ítem</span>
          </button>

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => setSupplementModalOpen(false)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={isBusy}
              className="rounded-lg bg-amber-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
            >
              {isBusy ? "Guardando…" : "Registrar ampliación"}
            </button>
          </div>
        </form>
      </dialog>
    </section>
  );
}
