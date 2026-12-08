import type { ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Camera,
  ClipboardCheck,
  FileSearch,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";

export type ApiConnectionPhase =
  | "checking"
  | "connected"
  | "degraded"
  | "disconnected";

interface AppShellProps {
  connectionPhase: ApiConnectionPhase;
  httpStatus: number | null;
  latencyMs: number | null;
  llmBackend: string | null;
  isLoading: boolean;
  onRefresh: () => void;
  onCancel: () => void;
  children: ReactNode;
}

interface NavItem {
  id: string;
  label: string;
  phaseBadge?: string;
  active?: boolean;
  icon: typeof Activity;
}

const NAV_ITEMS: NavItem[] = [
  {
    id: "system-health",
    label: "Estado del Sistema",
    active: true,
    icon: Activity,
  },
  {
    id: "claims-inbox",
    label: "Bandeja SLA",
    phaseBadge: "Fase 5",
    icon: ClipboardCheck,
  },
  {
    id: "mobile-capture",
    label: "Captura Móvil (WF 1)",
    phaseBadge: "Fase 5",
    icon: Camera,
  },
  {
    id: "adjuster-console",
    label: "Consola Perito (WF 2)",
    phaseBadge: "Fase 5",
    icon: FileSearch,
  },
  {
    id: "finops-dashboard",
    label: "Dashboard FinOps",
    phaseBadge: "Fase 5",
    icon: BarChart3,
  },
];

function getStatusBadge(
  phase: ApiConnectionPhase,
  httpStatus: number | null,
  latencyMs: number | null,
): {
  label: string;
  containerClass: string;
  dotClass: string;
} {
  switch (phase) {
    case "connected": {
      const statusText = httpStatus ? `HTTP ${httpStatus}` : "HTTP 200";
      const latencyText = latencyMs !== null ? ` · ${latencyMs} ms` : "";
      return {
        label: `API Conectada · ${statusText}${latencyText}`,
        containerClass:
          "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
        dotClass: "bg-emerald-400",
      };
    }
    case "degraded": {
      const statusText = httpStatus ? `HTTP ${httpStatus}` : "HTTP 503";
      return {
        label: `API Degradada · ${statusText}`,
        containerClass: "border-amber-500/40 bg-amber-500/15 text-amber-300",
        dotClass: "bg-amber-400",
      };
    }
    case "disconnected":
      return {
        label: "API Sin Conexión",
        containerClass: "border-rose-500/40 bg-rose-500/15 text-rose-300",
        dotClass: "bg-rose-400",
      };
    case "checking":
    default:
      return {
        label: "Verificando API…",
        containerClass: "border-slate-700 bg-slate-800/80 text-slate-300",
        dotClass: "bg-sky-400 animate-pulse",
      };
  }
}

export function AppShell({
  connectionPhase,
  httpStatus,
  latencyMs,
  llmBackend,
  isLoading,
  onRefresh,
  onCancel,
  children,
}: AppShellProps) {
  const badge = getStatusBadge(connectionPhase, httpStatus, latencyMs);

  return (
    <div className="min-h-screen bg-[#0b1120] text-slate-100 flex flex-col">
      <a href="#main-content" className="skip-link visually-hidden">
        Ir al contenido principal
      </a>

      <header className="sticky top-0 z-30 border-b border-slate-800 bg-[#111827]/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-sky-500/30 bg-sky-500/10 text-sky-400">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold tracking-tight text-slate-100 sm:text-base">
                VisioPeritaje IA
              </p>
              <p className="truncate text-xs text-slate-400">
                AutoClaim Vision AR · Consola Técnica Enterprise
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <div
              role="status"
              aria-live="polite"
              data-testid="api-health-badge"
              className={`inline-flex min-h-9 items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium tabular-nums ${badge.containerClass}`}
            >
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${badge.dotClass}`}
                aria-hidden="true"
              />
              <span>{badge.label}</span>
            </div>

            {llmBackend ? (
              <span className="hidden rounded-md border border-slate-700 bg-slate-900/90 px-2.5 py-1.5 text-xs font-medium text-slate-300 md:inline-flex">
                Motor VLM: <strong className="ml-1 text-sky-300">{llmBackend}</strong>
              </span>
            ) : null}

            <button
              type="button"
              onClick={onRefresh}
              disabled={isLoading}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-slate-100 transition-colors hover:border-slate-600 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <span>Reverificar</span>
            </button>

            {isLoading ? (
              <button
                type="button"
                onClick={onCancel}
                className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs font-medium text-rose-200 transition-colors hover:bg-rose-500/25"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Cancelar</span>
              </button>
            ) : null}
          </div>
        </div>

        <nav
          aria-label="Navegación móvil"
          className="border-t border-slate-800/80 px-4 py-2 lg:hidden"
        >
          <ul className="flex flex-wrap gap-2">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              if (item.active) {
                return (
                  <li key={item.id}>
                    <a
                      href="#main-content"
                      aria-current="page"
                      className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-300"
                    >
                      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>{item.label}</span>
                    </a>
                  </li>
                );
              }
              return (
                <li key={item.id}>
                  <span
                    aria-disabled="true"
                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-800 bg-[#0b1120] px-2.5 py-1.5 text-xs text-slate-400"
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden="true" />
                    <span>{item.label}</span>
                    {item.phaseBadge ? (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
                        {item.phaseBadge}
                      </span>
                    ) : null}
                  </span>
                </li>
              );
            })}
          </ul>
        </nav>
      </header>

      <div className="mx-auto flex w-full max-w-7xl flex-1 gap-6 px-4 py-6 sm:px-6">
        <aside className="hidden w-64 shrink-0 lg:block">
          <div className="rounded-xl border border-slate-800 bg-[#111827] p-3">
            <p className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Módulos de Plataforma
            </p>
            <nav aria-label="Navegación principal">
              <ul className="space-y-1">
                {NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  if (item.active) {
                    return (
                      <li key={item.id}>
                        <a
                          href="#main-content"
                          aria-current="page"
                          className="flex min-h-10 items-center justify-between rounded-lg border border-sky-500/35 bg-sky-500/15 px-3 py-2 text-sm font-medium text-sky-300"
                        >
                          <span className="flex items-center gap-2.5">
                            <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                            <span>{item.label}</span>
                          </span>
                          <span className="h-2 w-2 rounded-full bg-sky-400" aria-hidden="true" />
                        </a>
                      </li>
                    );
                  }
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        aria-disabled="true"
                        onClick={(event) => event.preventDefault()}
                        className="flex min-h-10 w-full cursor-not-allowed items-center justify-between rounded-lg px-3 py-2 text-left text-sm text-slate-400 opacity-75"
                      >
                        <span className="flex items-center gap-2.5">
                          <Icon className="h-4 w-4 shrink-0 text-slate-500" aria-hidden="true" />
                          <span>{item.label}</span>
                        </span>
                        {item.phaseBadge ? (
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] font-medium text-slate-400">
                            {item.phaseBadge}
                          </span>
                        ) : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>
          </div>
        </aside>

        <main id="main-content" tabIndex={-1} className="min-w-0 flex-1 space-y-6 focus:outline-none">
          {children}
        </main>
      </div>

      <footer className="border-t border-slate-800 bg-[#111827]/70">
        <div className="mx-auto flex max-w-7xl flex-col gap-1 px-4 py-3 text-xs text-slate-400 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <span>
            VisioPeritaje IA · Frontera IA sin montos vs. Motor Determinístico CESVI (`Decimal`)
          </span>
          <span>Art. 56 Ley 17.418 · Privacidad Ley 25.326 · Fase 0 / Sub-tarea 0.3</span>
        </div>
      </footer>
    </div>
  );
}
