import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  Edit3,
  FileCheck,
  Flame,
  Lock,
  ShieldAlert,
  X,
  XCircle,
} from "lucide-react";

import {
  adjustClaimSettlement,
  ApiClientError,
  calculateClaimSettlement,
  signOffClaimSettlement,
} from "../api/client";
import { ErrorAlert } from "./ErrorAlert";
import {
  ACTION_LABELS,
  AUDIT_STATUS_LABELS,
  formatArs,
  formatDateTimeAr,
  LIQUIDATION_STATUS_LABELS,
  parseDecimalDisplay,
  PIECE_LABELS,
  type ClaimDetailResponse,
  type ItemAuditStatus,
  type PieceCode,
  type SettlementAdjustRequest,
  type SettlementAuditLineItem,
  type SettlementResponse,
  type SignOffDecision,
  type UserRole,
} from "../types/domain";

interface CesviAuditPanelProps {
  claim: ClaimDetailResponse;
  userRole: UserRole;
  liveSettlement: SettlementResponse | null;
  selectedPieceCode: PieceCode | null;
  onSelectPiece: (pieceCode: PieceCode | null) => void;
  onSettlementUpdated: (settlement: SettlementResponse) => void;
}

interface DisplayAuditLine {
  codigo_pieza: PieceCode;
  display_name: string;
  status: ItemAuditStatus;
  tallerSummary: string;
  cesviSummary: string;
  cotizado_ars: string;
  homologado_ars: string;
  numero_parte_oem: string | null;
  ajuste_manual_aplicado: boolean;
  horas_chapa_baremo: string;
  panos_pintura_baremo: string;
  costo_repuesto_oem_ars: string;
  editable: boolean;
}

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
  if (liveSettlement) {
    return liveSettlement.desglose_auditoria.map((item: SettlementAuditLineItem) => {
      const isExcluded =
        item.status === "EXCLUIDO_PREEXISTENCIA" ||
        item.status === "RECHAZADO_PIEZA_INTACTA";
      const tallerDetail = item.accion_cotizada
        ? `${ACTION_LABELS[item.accion_cotizada]} · ${item.horas_chapa_cotizadas}h chapa · ${item.panos_pintura_cotizados} paños`
        : "Sin ítem cotizado por taller";
      const cesviDetail = isExcluded
        ? item.nota
        : `${item.accion_oficial ? ACTION_LABELS[item.accion_oficial] : "Baremo CESVI"} · ${item.horas_chapa_baremo}h chapa · ${item.panos_pintura_baremo} paños`;
      return {
        codigo_pieza: item.codigo_pieza,
        display_name: item.display_name,
        status: item.status,
        tallerSummary: tallerDetail,
        cesviSummary: cesviDetail,
        cotizado_ars: item.cotizado_ars,
        homologado_ars: item.homologado_ars,
        numero_parte_oem: item.numero_parte_oem,
        ajuste_manual_aplicado: item.ajuste_manual_aplicado,
        horas_chapa_baremo: item.horas_chapa_baremo,
        panos_pintura_baremo: item.panos_pintura_baremo,
        costo_repuesto_oem_ars: item.costo_repuesto_oem_ars,
        editable: !isExcluded,
      };
    });
  }

  const liq = claim.liquidacion_oficial;
  if (!liq) {
    return [];
  }

  const budgetItems = claim.presupuestos[0]?.items ?? [];
  const detections = claim.dictamenes_ia[0]?.detecciones ?? [];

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
      ? `Taller pide: ${bItem.descripcion_taller}`
      : "Taller pide: Partida presupuestada";

    let cesviSummary =
      typeof raw.nota === "string" && raw.nota
        ? raw.nota
        : "Homologación determinística contra baremo CESVI";
    if (!raw.nota) {
      if (status === "RECHAZADO_PIEZA_INTACTA") {
        cesviSummary = "Análisis VLM: Pieza sin daño estructural ni óptico";
      } else if (status === "EXCLUIDO_PREEXISTENCIA") {
        cesviSummary =
          "Excluida: daño ya registrado en fotos de alta de póliza";
      } else if (det) {
        cesviSummary = `Baremo CESVI: ${ACTION_LABELS[det.accion_tecnica_prescrita]} (homologado)`;
      }
    }

    return {
      codigo_pieza: pieceCode,
      display_name: displayName,
      status,
      tallerSummary,
      cesviSummary,
      cotizado_ars: String(raw.cotizado_ars ?? bItem?.subtotal_item_cotizado ?? "0.00"),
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
  onSelectPiece,
  onSettlementUpdated,
}: CesviAuditPanelProps) {
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [statusFeedback, setStatusFeedback] = useState<string | null>(null);

  const [adjustModalOpen, setAdjustModalOpen] = useState(false);
  const [adjustPiece, setAdjustPiece] = useState<PieceCode>("PIEZA_GUARDABARROS_DEL_IZQ");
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
  const [signOffLocalError, setSignOffLocalError] = useState<string | null>(null);

  const adjustDialogRef = useRef<HTMLDialogElement | null>(null);
  const signOffDialogRef = useRef<HTMLDialogElement | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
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
        setStatusFeedback(
          "Liquidación determinística recalculada contra baremo oficial CESVI.",
        );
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

  const openAdjustModal = () => {
    const defaultLine =
      editableLines.find((l) => l.codigo_pieza === selectedPieceCode) ??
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
        "Ingrese un motivo técnico de al menos 5 caracteres para el AuditLog.",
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
        setStatusFeedback(
          `Ajuste manual auditado guardado en AuditLog (${res.data.audit_log_id?.slice(0, 8) ?? "OK"}).`,
        );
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
        "Debe informar un motivo de al menos 5 caracteres para rechazar el presupuesto.",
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
          `Sign-off ERP completado (${LIQUIDATION_STATUS_LABELS[res.data.estado_liquidacion]}).`,
        );
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        setSignOffLocalError(
          err instanceof ApiClientError
            ? err.message
            : "No se pudo completar el sign-off.",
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
      className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2
            id="cesvi-audit-heading"
            className="text-xs font-semibold uppercase tracking-wider text-slate-200"
          >
            Auditoría Baremo CESVI vs Presupuesto Taller
          </h2>
          <p className="mt-0.5 text-[11px] text-sky-300">
            Liquidación Determinística ACID (`Decimal` · Sin alucinación financiera IA)
          </p>
        </div>

        <div className="flex items-center gap-2">
          {isPeritoOrFraude ? (
            <button
              type="button"
              disabled={!canCalculate}
              onClick={() => void handleCalculate()}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Calculator className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{liq ? "Recalcular Baremo" : "Calcular Baremo CESVI"}</span>
            </button>
          ) : null}

          {isBusy ? (
            <button
              type="button"
              onClick={() => controllerRef.current?.abort()}
              className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1.5 text-xs font-medium text-rose-200"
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
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
          <span>{statusFeedback}</span>
        </div>
      ) : null}

      {/* 3 KPIs superiores Wireframe 2 */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5">
          <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Presupuesto Taller
          </p>
          <p
            data-testid="kpi-presupuesto-taller"
            className="mt-1 text-xl font-bold tabular-nums text-white"
          >
            {liq
              ? formatArs(liq.total_presupuesto_taller, { decimals: 0 })
              : formatArs(claim.presupuestos[0]?.total_presupuestado, { decimals: 0 })}
          </p>
        </article>

        <article className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5">
          <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Baremo CESVI
          </p>
          <p
            data-testid="kpi-baremo-cesvi"
            className="mt-1 text-xl font-bold tabular-nums text-sky-300"
          >
            {liq ? formatArs(liq.total_baremo_cesvi, { decimals: 0 }) : "—"}
          </p>
        </article>

        <article className="rounded-xl border border-rose-500/45 bg-rose-950/25 p-3.5">
          <p className="text-[11px] font-medium uppercase tracking-wider text-rose-300">
            Sobreprecio Detectado
          </p>
          <p
            data-testid="kpi-sobreprecio"
            className="mt-1 text-xl font-bold tabular-nums text-rose-300"
          >
            {liq
              ? `- ${formatArs(liq.ahorro_sobreprecio_detectado, { decimals: 0 }).replace("- ", "")} (${ahorroPct}%)`
              : "—"}
          </p>
        </article>
      </div>

      {/* Desglose pieza por pieza */}
      <div className="space-y-2.5">
        {displayLines.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-4 text-xs text-slate-400">
            Presione <strong>Calcular Baremo CESVI</strong> para generar la auditoría línea por
            línea contra el catálogo de mano de obra y repuestos OEM por VIN.
          </div>
        ) : (
          displayLines.map((line, index) => {
            const isSelected = selectedPieceCode === line.codigo_pieza;
            return (
              <div
                key={`${line.codigo_pieza}-${index}`}
                onClick={() =>
                  onSelectPiece(isSelected ? null : line.codigo_pieza)
                }
                className={`cursor-pointer rounded-xl border p-3.5 transition-colors ${
                  isSelected
                    ? "border-sky-400 bg-sky-950/25"
                    : "border-slate-800 bg-[#0b1120] hover:border-slate-700"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-white">
                      Pieza {index + 1}: {line.display_name}
                    </span>
                    {line.numero_parte_oem ? (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        OEM {line.numero_parte_oem}
                      </span>
                    ) : null}
                    {line.ajuste_manual_aplicado ? (
                      <span className="rounded border border-sky-500/40 bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                        Ajuste manual
                      </span>
                    ) : null}
                  </div>

                  <span
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-bold uppercase ${getAuditBadgeClass(
                      line.status,
                    )}`}
                  >
                    {AUDIT_STATUS_LABELS[line.status]}
                  </span>
                </div>

                <div className="mt-2 space-y-1 text-xs">
                  <div className="flex items-center justify-between gap-2 text-slate-300">
                    <span className="truncate">• {line.tallerSummary}</span>
                    <span className="shrink-0 font-mono font-medium tabular-nums text-slate-200">
                      {formatArs(line.cotizado_ars)}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-emerald-300">
                    <span className="truncate">• {line.cesviSummary}</span>
                    <span className="shrink-0 font-mono font-semibold tabular-nums">
                      {formatArs(line.homologado_ars)}
                    </span>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Liquidación Final Homologada por Baremo */}
      {liq ? (
        <div className="rounded-xl border border-sky-500/45 bg-sky-950/20 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-sky-300">
              Liquidación Final Homologada por Baremo
            </h3>
            <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
              {liqStatus ? LIQUIDATION_STATUS_LABELS[liqStatus] : "—"}
            </span>
          </div>

          <dl className="space-y-1.5 text-xs">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-slate-300">Total Homologado Baremo CESVI + VIN</dt>
              <dd className="font-mono font-medium tabular-nums text-slate-100">
                {formatArs(liq.total_baremo_cesvi)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-rose-300">
                Franquicia Póliza Deducible a cargo del Asegurado ({claim.poliza.tipo_franquicia})
              </dt>
              <dd className="font-mono font-medium tabular-nums text-rose-300">
                - {formatArs(liq.monto_franquicia_aplicada)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 border-t border-slate-700/80 pt-2">
              <dt className="text-sm font-bold text-white">
                TOTAL A INDEMNIZAR NETO:
              </dt>
              <dd
                data-testid="kpi-neto-indemnizar"
                className="font-mono text-xl font-bold tabular-nums text-emerald-300"
              >
                {formatArs(liq.monto_a_indemnizar_neto)}
              </dd>
            </div>
          </dl>

          {/* Barra visual Umbral Destrucción Total 80% */}
          <div className="space-y-1.5 pt-1">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-300">
                Ratio Destrucción Total (Límite 80%):{" "}
                <strong className="font-mono text-white">
                  {liq.ratio_destruccion_total_pct}%
                </strong>{" "}
                de {formatArs(liq.suma_asegurada_referencia, { decimals: 0 })}
              </span>
              <span
                className={`font-mono text-[11px] font-bold ${
                  liq.es_destruccion_total ? "text-orange-300" : "text-emerald-300"
                }`}
              >
                {liq.es_destruccion_total
                  ? "[DESTRUCCIÓN TOTAL ≥ 80% — EXC-07]"
                  : "[DESESTIMADA - REPARABLE]"}
              </span>
            </div>

            <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-900">
              <div
                className={`h-full rounded-full ${
                  liq.es_destruccion_total ? "bg-orange-500" : "bg-sky-400"
                }`}
                style={{ width: `${ratioBarWidth}%` }}
              />
              <span
                title="Umbral legal Destrucción Total 80%"
                className="absolute top-0 h-full w-0.5 bg-amber-300"
                style={{ left: "80%" }}
              />
            </div>
          </div>
        </div>
      ) : null}

      {isBlockedByFraud ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-rose-500/50 bg-rose-950/35 p-3.5 text-xs text-rose-100"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
          <div>
            <p className="font-semibold text-rose-200">
              Orden de pago bloqueada por alerta antifraude pgvector (Regla EXC-03)
            </p>
            <p className="mt-0.5 text-rose-200/85">
              Solo un perfil <strong>GERENTE_ANTIFRAUDE</strong> puede rechazar formalmente el
              expediente. La aprobación automática queda deshabilitada.
            </p>
          </div>
        </div>
      ) : null}

      {/* Trazabilidad post Sign-off */}
      {isFinalized && liq ? (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/20 p-3.5 text-xs text-emerald-100 space-y-1">
          <div className="flex items-center gap-2 font-semibold text-emerald-200">
            <FileCheck className="h-4 w-4" aria-hidden="true" />
            <span>
              Resolución Oficial Inmutable (
              {liqStatus ? LIQUIDATION_STATUS_LABELS[liqStatus] : "Finalizada"})
            </span>
          </div>
          <p className="text-slate-300">
            Fecha Sign-Off: {formatDateTimeAr(liq.aprobado_en)}
            {liveSettlement?.audit_log_id
              ? ` · AuditLog: ${liveSettlement.audit_log_id}`
              : ""}
          </p>
          {liveSettlement?.erp_payload_json &&
          typeof liveSettlement.erp_payload_json.sha256_integrity === "string" ? (
            <p className="font-mono text-[11px] text-emerald-300">
              ERP SHA-256: {liveSettlement.erp_payload_json.sha256_integrity}
            </p>
          ) : null}
        </div>
      ) : null}

      {/* Barra de acciones Human-in-the-Loop */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-slate-800 pt-3">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!canAdjust}
            onClick={openAdjustModal}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-slate-200 transition-colors hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Modificar Horas Manualmente</span>
          </button>

          <button
            type="button"
            disabled={!canReject}
            onClick={() => {
              setSignOffMotivo("");
              setSignOffLocalError(null);
              setSignOffDialogDecision("RECHAZAR");
            }}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-rose-500/45 bg-rose-500/15 px-3 py-2 text-xs font-medium text-rose-200 transition-colors hover:bg-rose-500/25 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Rechazar Presupuesto Taller</span>
          </button>
        </div>

        <button
          type="button"
          disabled={!canApprove}
          onClick={() => {
            setSignOffMotivo("");
            setSignOffLocalError(null);
            setSignOffDialogDecision(approveDecision);
          }}
          className={`inline-flex min-h-11 items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-45 ${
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
              ? `CONFIRMAR DESTRUCCIÓN TOTAL (${formatArs(liq.monto_a_indemnizar_neto)})`
              : `APROBAR Y EMITIR ORDEN DE REPARACIÓN (${formatArs(liq?.monto_a_indemnizar_neto)})`}
          </span>
        </button>
      </div>

      {/* Modal Nativo <dialog>: Ajuste Manual Auditado (Modern Web Guidance) */}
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
                Ajuste Manual Auditado (Baremo CESVI)
              </h1>
              <p className="mt-0.5 text-xs text-slate-400">
                Cada modificación queda registrada en <code>audit_logs</code> con motivo
                obligatorio. Las piezas intactas o preexistentes están bloqueadas.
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
              Pieza habilitada para ajuste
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
                  {line.display_name} ({AUDIT_STATUS_LABELS[line.status]})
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
            <span>Excluir esta pieza de la liquidación oficial ($0,00)</span>
          </label>

          <div>
            <label
              htmlFor="adjust-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Motivo técnico del ajuste (mín. 5 caracteres)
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
              {isBusy ? "Guardando…" : "Guardar Ajuste Auditado"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal Nativo <dialog>: Confirmación Sign-Off Human-in-the-Loop */}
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
                  ? "Confirmar Rechazo de Presupuesto"
                  : signOffDialogDecision === "CONFIRMAR_DESTRUCCION_TOTAL"
                    ? "Confirmar Destrucción Total (Art. 80%)"
                    : "Aprobar y Emitir Orden de Reparación"}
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
              ? `Se cerrará la liquidación del siniestro ${claim.numero_siniestro} como RECHAZADA generando trazabilidad inmutable en AuditLog.`
              : `Se emitirá el payload ERP firmado con SHA-256 para ${claim.numero_siniestro} por un neto oficial de ${formatArs(
                  liq?.monto_a_indemnizar_neto,
                )}. Esta acción es irreversible.`}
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
                Código de taller asignado (opcional)
              </label>
              <input
                id="signoff-workshop"
                type="text"
                value={signOffWorkshopCode}
                onChange={(e) => setSignOffWorkshopCode(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-sm text-slate-100"
              />
            </div>
          ) : null}

          <div>
            <label
              htmlFor="signoff-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              {signOffDialogDecision === "RECHAZAR"
                ? "Motivo de rechazo (obligatorio, mín. 5 caracteres)"
                : "Observaciones de cierre pericial (opcional)"}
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
                  ? "Indique causa formal de rechazo…"
                  : "Notas para archivo de liquidación…"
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
                  ? "Confirmar Rechazo"
                  : "Confirmar Sign-Off ERP"}
            </button>
          </div>
        </form>
      </dialog>
    </section>
  );
}
