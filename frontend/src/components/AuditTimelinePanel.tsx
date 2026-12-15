import { useCallback, useEffect, useRef, useState } from "react";
import {
  Calculator,
  Camera,
  CheckCircle2,
  Edit3,
  History,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

import { ApiClientError, listClaimAuditLogs } from "../api/client";
import {
  AUDIT_ACTION_LABELS,
  formatDateTimeAr,
  ROLE_LABELS,
  type ClaimAuditLogItemResponse,
} from "../types/domain";
import { ErrorAlert } from "./ErrorAlert";

interface AuditTimelinePanelProps {
  claimId: string;
  refreshKey: number;
}

function getActionStyle(accion: string): {
  badgeClass: string;
  icon: typeof History;
} {
  switch (accion) {
    case "SETTLEMENT_SIGN_OFF":
      return {
        badgeClass: "border-emerald-500/45 bg-emerald-500/15 text-emerald-300",
        icon: CheckCircle2,
      };
    case "SETTLEMENT_MANUAL_ADJUST":
      return {
        badgeClass: "border-sky-500/45 bg-sky-500/15 text-sky-300",
        icon: Edit3,
      };
    case "ANTIFRAUD_FALSE_POSITIVE_CLEARED":
      return {
        badgeClass: "border-amber-500/45 bg-amber-500/15 text-amber-300",
        icon: ShieldCheck,
      };
    case "FRAUD_CONFIRMED_REJECTED":
      return {
        badgeClass: "border-rose-500/45 bg-rose-500/15 text-rose-300",
        icon: ShieldAlert,
      };
    case "VEHICLE_ONBOARDING_PHOTOS_UPLOADED":
      return {
        badgeClass: "border-indigo-500/45 bg-indigo-500/15 text-indigo-300",
        icon: Camera,
      };
    case "SETTLEMENT_CALCULATE":
    default:
      return {
        badgeClass: "border-slate-600 bg-slate-800 text-slate-200",
        icon: Calculator,
      };
  }
}

export function AuditTimelinePanel({
  claimId,
  refreshKey,
}: AuditTimelinePanelProps) {
  const [items, setItems] = useState<ClaimAuditLogItemResponse[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<ApiClientError | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const loadLogs = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const res = await listClaimAuditLogs(claimId, controller.signal);
      if (controllerRef.current === controller) {
        setItems(res.data.items);
      }
    } catch (err) {
      if (controllerRef.current === controller) {
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError(
                "No se pudo cargar el historial de auditoría del expediente.",
                { code: "AUDIT_LOGS_FETCH_ERROR" },
              ),
        );
      }
    } finally {
      if (controllerRef.current === controller) {
        setIsLoading(false);
        controllerRef.current = null;
      }
    }
  }, [claimId]);

  useEffect(() => {
    void loadLogs();
    return () => {
      controllerRef.current?.abort();
    };
  }, [loadLogs, refreshKey]);

  return (
    <section
      aria-labelledby="audit-timeline-heading"
      className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3.5"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <History className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <h2
            id="audit-timeline-heading"
            className="text-xs font-semibold uppercase tracking-wider text-slate-200"
          >
            Historial de auditoría ({items.length})
          </h2>
        </div>

        <button
          type="button"
          disabled={isLoading}
          onClick={() => void loadLogs()}
          aria-label="Actualizar historial de auditoría"
          title="Actualizar"
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 transition-colors hover:bg-slate-700 disabled:opacity-50"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
        </button>
      </div>

      {error ? (
        <ErrorAlert
          error={error}
          onRetry={() => void loadLogs()}
          onDismiss={() => setError(null)}
        />
      ) : null}

      {isLoading && items.length === 0 ? (
        <div className="space-y-2">
          {[1, 2].map((n) => (
            <div
              key={n}
              className="h-20 animate-pulse rounded-xl border border-slate-800 bg-slate-900/70"
            />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-700 bg-[#0b1120] p-5 text-center text-xs text-slate-400">
          Todavía no hay movimientos asentados en la bitácora de este siniestro.
        </div>
      ) : (
        <ol className="space-y-2.5">
          {items.map((entry) => {
            const { badgeClass, icon: Icon } = getActionStyle(entry.accion);
            const actionLabel =
              AUDIT_ACTION_LABELS[entry.accion] ?? entry.accion;
            const hasSnapshots = Boolean(
              entry.valores_anteriores_json || entry.valores_nuevos_json,
            );

            return (
              <li
                key={entry.id}
                className="rounded-xl border border-slate-800 bg-[#0b1120] p-3.5 space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-semibold ${badgeClass}`}
                  >
                    <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{actionLabel}</span>
                  </span>
                  <span className="text-[11px] tabular-nums text-slate-400">
                    {formatDateTimeAr(entry.created_at)}
                  </span>
                </div>

                {entry.motivo ? (
                  <p className="text-xs text-slate-200">{entry.motivo}</p>
                ) : null}

                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                  <span>
                    {entry.user_nombre ?? entry.user_email ?? "Sistema"}
                    {entry.user_rol ? ` · ${ROLE_LABELS[entry.user_rol]}` : ""}
                  </span>
                  {entry.request_id ? (
                    <span className="font-mono text-[10px] text-slate-500">
                      Ref. {entry.request_id.slice(0, 8)}
                    </span>
                  ) : null}
                </div>

                {hasSnapshots ? (
                  <details className="ui-details rounded-lg border border-slate-800 bg-[#111827] px-3 py-2 text-xs">
                    <summary className="cursor-pointer font-medium text-sky-300">
                      Ver detalle técnico del cambio
                    </summary>
                    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {entry.valores_anteriores_json ? (
                        <div>
                          <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                            Valor anterior
                          </p>
                          <pre className="max-h-40 overflow-auto rounded border border-slate-800 bg-[#0b1120] p-2 font-mono text-[10px] text-slate-300">
                            {JSON.stringify(
                              entry.valores_anteriores_json,
                              null,
                              2,
                            )}
                          </pre>
                        </div>
                      ) : null}
                      {entry.valores_nuevos_json ? (
                        <div>
                          <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                            Valor nuevo
                          </p>
                          <pre className="max-h-40 overflow-auto rounded border border-slate-800 bg-[#0b1120] p-2 font-mono text-[10px] text-emerald-200">
                            {JSON.stringify(entry.valores_nuevos_json, null, 2)}
                          </pre>
                        </div>
                      ) : null}
                    </div>
                  </details>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
