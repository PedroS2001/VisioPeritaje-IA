import type { ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Camera,
  ClipboardCheck,
  FileSearch,
  LogOut,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  X,
} from "lucide-react";

import {
  ROLE_LABELS,
  type AppView,
  type AuthenticatedUserResponse,
} from "../types/domain";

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
  activeView?: AppView;
  onNavigate?: (view: AppView) => void;
  currentUser?: AuthenticatedUserResponse | null;
  onLogout?: () => void;
  children: ReactNode;
}

interface NavItem {
  id: AppView;
  label: string;
  subtitle: string;
  icon: typeof Activity;
  restrictedForTaller?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  {
    id: "claims-inbox",
    label: "Bandeja SLA",
    subtitle: "Expedientes y Art. 56",
    icon: ClipboardCheck,
  },
  {
    id: "mobile-capture",
    label: "Captura Móvil (WF 1)",
    subtitle: "Asistente WebP 1024",
    icon: Camera,
  },
  {
    id: "adjuster-console",
    label: "Consola Perito (WF 2)",
    subtitle: "Auditoría CESVI & SVG",
    icon: FileSearch,
  },
  {
    id: "finops-dashboard",
    label: "Dashboard FinOps",
    subtitle: "Tokens, USD y Antifraude",
    icon: BarChart3,
    restrictedForTaller: true,
  },
  {
    id: "system-health",
    label: "Estado del Sistema",
    subtitle: "Postgres, Redis & VLM",
    icon: Activity,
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

function getProviderLabel(llmBackend: string | null): string {
  if (!llmBackend) {
    return "—";
  }
  if (llmBackend === "gemini") {
    return "Gemini Cloud";
  }
  if (llmBackend === "local_ollama") {
    return "Ollama Local";
  }
  if (llmBackend === "mock") {
    return "Mock Determinístico";
  }
  return llmBackend;
}

export function AppShell({
  connectionPhase,
  httpStatus,
  latencyMs,
  llmBackend,
  isLoading,
  onRefresh,
  onCancel,
  activeView = "system-health",
  onNavigate,
  currentUser = null,
  onLogout,
  children,
}: AppShellProps) {
  const badge = getStatusBadge(connectionPhase, httpStatus, latencyMs);
  const isTaller = currentUser?.rol === "TALLER";

  return (
    <div className="flex min-h-screen flex-col bg-[#0b1120] text-slate-100">
      <a href="#main-content" className="skip-link visually-hidden">
        Ir al contenido principal
      </a>

      <header className="sticky top-0 z-30 border-b border-slate-800 bg-[#111827]/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-3 py-2 sm:gap-3 sm:px-6 sm:py-3">
          <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-sky-500/30 bg-sky-500/10 text-sky-400 sm:h-10 sm:w-10">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold tracking-tight text-slate-100 sm:text-base">
                VisioPeritaje IA
              </p>
              <p className="hidden truncate text-xs text-slate-400 sm:block">
                AutoClaim Vision AR · Consola Técnica Enterprise
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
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
              <span
                data-testid="active-vlm-badge"
                className="hidden rounded-md border border-slate-700 bg-slate-900/90 px-2.5 py-1.5 text-xs font-medium text-slate-300 md:inline-flex"
              >
                Proveedor VLM:{" "}
                <strong className="ml-1 text-sky-300">
                  {getProviderLabel(llmBackend)}
                </strong>
              </span>
            ) : null}

            {currentUser ? (
              <div className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-slate-700 bg-slate-900/90 px-2.5 py-1 text-xs">
                <UserCheck
                  className="h-3.5 w-3.5 shrink-0 text-sky-400"
                  aria-hidden="true"
                />
                <span className="max-w-[140px] truncate font-medium text-slate-100 sm:max-w-[180px]">
                  {currentUser.nombre_completo}
                </span>
                <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                  {ROLE_LABELS[currentUser.rol]}
                </span>
              </div>
            ) : null}

            <button
              type="button"
              onClick={onRefresh}
              disabled={isLoading}
              aria-label="Reverificar estado de API"
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:border-slate-600 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <span className="hidden sm:inline">Reverificar</span>
            </button>

            {isLoading ? (
              <button
                type="button"
                onClick={onCancel}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 transition-colors hover:bg-rose-500/25"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Cancelar</span>
              </button>
            ) : null}

            {currentUser && onLogout ? (
              <button
                type="button"
                onClick={onLogout}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:border-rose-500/40 hover:bg-rose-950/40 hover:text-rose-200"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Salir</span>
              </button>
            ) : null}
          </div>
        </div>

        <nav
          aria-label="Navegación móvil"
          className="border-t border-slate-800/80 px-3 py-1.5 lg:hidden"
        >
          <ul className="flex flex-nowrap gap-1.5 overflow-x-auto pb-0.5">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeView === item.id;
              const isLocked = Boolean(item.restrictedForTaller && isTaller);
              return (
                <li key={item.id} className="shrink-0">
                  <button
                    type="button"
                    disabled={!onNavigate || isLocked}
                    aria-current={isActive ? "page" : undefined}
                    onClick={() => onNavigate?.(item.id)}
                    className={`inline-flex min-h-8 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                      isActive
                        ? "border-sky-500/45 bg-sky-500/15 text-sky-300"
                        : isLocked || !onNavigate
                          ? "cursor-not-allowed border-slate-800 bg-[#0b1120] text-slate-500 opacity-70"
                          : "border-slate-800 bg-[#0b1120] text-slate-300 hover:border-slate-700 hover:bg-slate-800"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{item.label}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
      </header>

      <div className="mx-auto flex w-full max-w-7xl flex-1 gap-6 px-4 py-6 sm:px-6">
        <aside className="hidden w-64 shrink-0 lg:block">
          <div className="sticky top-24 rounded-xl border border-slate-800 bg-[#111827] p-3">
            <p className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Módulos de Plataforma
            </p>
            <nav aria-label="Navegación principal">
              <ul className="space-y-1">
                {NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeView === item.id;
                  const isLocked = Boolean(item.restrictedForTaller && isTaller);
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        disabled={!onNavigate || isLocked}
                        aria-current={isActive ? "page" : undefined}
                        onClick={() => onNavigate?.(item.id)}
                        className={`flex min-h-11 w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm transition-colors ${
                          isActive
                            ? "border-sky-500/40 bg-sky-500/15 font-medium text-sky-200"
                            : isLocked || !onNavigate
                              ? "cursor-not-allowed border-transparent text-slate-500 opacity-65"
                              : "border-transparent text-slate-300 hover:border-slate-800 hover:bg-slate-800/70 hover:text-white"
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-2.5">
                          <Icon
                            className={`h-4 w-4 shrink-0 ${
                              isActive ? "text-sky-400" : "text-slate-400"
                            }`}
                            aria-hidden="true"
                          />
                          <span className="min-w-0">
                            <span className="block truncate">{item.label}</span>
                            <span className="block truncate text-[11px] text-slate-400">
                              {isLocked ? "Solo Perito / Antifraude" : item.subtitle}
                            </span>
                          </span>
                        </span>
                        {isActive ? (
                          <span
                            className="h-2 w-2 shrink-0 rounded-full bg-sky-400"
                            aria-hidden="true"
                          />
                        ) : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>
          </div>
        </aside>

        <main
          id="main-content"
          tabIndex={-1}
          className="min-w-0 flex-1 space-y-6 focus:outline-none"
        >
          {children}
        </main>
      </div>

      <footer className="border-t border-slate-800 bg-[#111827]/70">
        <div className="mx-auto flex max-w-7xl flex-col gap-1 px-4 py-3 text-xs text-slate-400 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <span>
            VisioPeritaje IA · Frontera IA sin montos vs. Motor Determinístico CESVI (`Decimal`)
          </span>
          <span>Art. 56 Ley 17.418 · Privacidad Ley 25.326 · Fase 5 Operativa</span>
        </div>
      </footer>
    </div>
  );
}
