import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Camera,
  ClipboardCheck,
  FileSearch,
  Lock,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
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
  httpStatus?: number | null;
  latencyMs?: number | null;
  llmBackend?: string | null;
  isLoading: boolean;
  onRefresh?: () => void;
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
  icon: typeof Activity;
  restrictedForTaller?: boolean;
}

const SIDEBAR_STORAGE_KEY = "visio_sidebar_expanded";

const NAV_ITEMS: NavItem[] = [
  {
    id: "claims-inbox",
    label: "Siniestros",
    icon: ClipboardCheck,
  },
  {
    id: "mobile-capture",
    label: "Captura",
    icon: Camera,
  },
  {
    id: "adjuster-console",
    label: "Consola Perito",
    icon: FileSearch,
  },
  {
    id: "finops-dashboard",
    label: "FinOps",
    icon: BarChart3,
    restrictedForTaller: true,
  },
  {
    id: "system-health",
    label: "Sistema",
    icon: Activity,
  },
];

function getStatusDot(phase: ApiConnectionPhase): {
  label: string;
  containerClass: string;
  dotClass: string;
} {
  switch (phase) {
    case "connected":
      return {
        label: "En línea",
        containerClass:
          "border-emerald-500/35 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20",
        dotClass: "bg-emerald-400",
      };
    case "degraded":
      return {
        label: "Degradado",
        containerClass:
          "border-amber-500/40 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25",
        dotClass: "bg-amber-400",
      };
    case "disconnected":
      return {
        label: "Sin conexión",
        containerClass:
          "border-rose-500/40 bg-rose-500/15 text-rose-300 hover:bg-rose-500/25",
        dotClass: "bg-rose-400",
      };
    case "checking":
    default:
      return {
        label: "Verificando…",
        containerClass: "border-slate-700 bg-slate-800/80 text-slate-300",
        dotClass: "bg-sky-400 animate-pulse",
      };
  }
}

export function AppShell({
  connectionPhase,
  isLoading,
  onCancel,
  activeView = "claims-inbox",
  onNavigate,
  currentUser = null,
  onLogout,
  children,
}: AppShellProps) {
  const [isSidebarExpanded, setIsSidebarExpanded] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true";
    } catch {
      return false;
    }
  });
  const [mobileFallbackOpen, setMobileFallbackOpen] = useState(false);
  const mobileMenuRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_STORAGE_KEY, String(isSidebarExpanded));
    } catch {
      // Ignorar si almacenamiento bloqueado
    }
  }, [isSidebarExpanded]);

  const badge = getStatusDot(connectionPhase);
  const isTaller = currentUser?.rol === "TALLER";
  const activeItem = NAV_ITEMS.find((item) => item.id === activeView);

  const handleToggleMobileMenu = () => {
    const el = mobileMenuRef.current as (HTMLElement & {
      togglePopover?: () => void;
    }) | null;
    if (el && typeof el.togglePopover === "function") {
      el.togglePopover();
      return;
    }
    setMobileFallbackOpen((prev) => !prev);
  };

  const handleSelectView = (view: AppView) => {
    onNavigate?.(view);
    const el = mobileMenuRef.current as (HTMLElement & {
      hidePopover?: () => void;
    }) | null;
    if (el && typeof el.hidePopover === "function") {
      try {
        el.hidePopover();
      } catch {
        // Ignorar si ya estaba cerrado
      }
    }
    setMobileFallbackOpen(false);
  };

  return (
    <div className="flex min-h-screen flex-col bg-[#0b1120] text-slate-100">
      <a href="#main-content" className="skip-link visually-hidden">
        Ir al contenido principal
      </a>

      <header className="sticky top-0 z-30 h-[52px] border-b border-slate-800 bg-[#111827]/95 backdrop-blur">
        <div className="mx-auto flex h-full max-w-[1440px] items-center justify-between gap-2 px-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={handleToggleMobileMenu}
              aria-label="Abrir navegación"
              aria-controls="mobile-nav-popover"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/80 text-slate-200 transition-colors hover:bg-slate-800 lg:hidden"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>

            <button
              type="button"
              onClick={() => setIsSidebarExpanded((prev) => !prev)}
              aria-expanded={isSidebarExpanded}
              aria-label={
                isSidebarExpanded
                  ? "Colapsar menú lateral"
                  : "Expandir menú lateral"
              }
              title={
                isSidebarExpanded
                  ? "Colapsar menú lateral"
                  : "Expandir menú lateral"
              }
              className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/80 text-slate-300 transition-colors hover:border-slate-600 hover:bg-slate-800 hover:text-white lg:inline-flex"
            >
              {isSidebarExpanded ? (
                <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
              ) : (
                <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
              )}
            </button>

            <div className="flex min-w-0 items-center gap-2">
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-sky-500/30 bg-sky-500/10 text-sky-400">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              </div>
              <span className="truncate text-sm font-semibold tracking-tight text-slate-100">
                VisioPeritaje IA
              </span>
              {activeItem ? (
                <span className="hidden items-center gap-2 text-xs text-slate-400 sm:inline-flex">
                  <span aria-hidden="true" className="text-slate-600">
                    /
                  </span>
                  <span className="truncate font-medium text-slate-300">
                    {activeItem.label}
                  </span>
                </span>
              ) : null}
            </div>
          </div>

          <div className="flex shrink-0 flex-nowrap items-center gap-2">
            <button
              type="button"
              role="status"
              aria-live="polite"
              data-testid="api-health-badge"
              onClick={() => handleSelectView("system-health")}
              title="Ver estado de servicios"
              className={`inline-flex h-8 items-center gap-1.5 rounded-full border px-2.5 text-xs font-medium transition-colors ${badge.containerClass}`}
            >
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${badge.dotClass}`}
                aria-hidden="true"
              />
              <span className="hidden sm:inline">{badge.label}</span>
            </button>

            {isLoading ? (
              <button
                type="button"
                onClick={onCancel}
                aria-label="Cancelar verificación"
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 text-xs font-medium text-rose-200 transition-colors hover:bg-rose-500/25"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Cancelar</span>
              </button>
            ) : null}

            {currentUser ? (
              <div
                title={`${currentUser.nombre_completo} (${ROLE_LABELS[currentUser.rol]})`}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 text-xs"
              >
                <UserCheck
                  className="h-3.5 w-3.5 shrink-0 text-sky-400"
                  aria-hidden="true"
                />
                <span className="hidden max-w-[130px] truncate font-medium text-slate-100 sm:inline">
                  {currentUser.nombre_completo}
                </span>
                <span className="hidden rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300 md:inline">
                  {ROLE_LABELS[currentUser.rol]}
                </span>
              </div>
            ) : null}

            {currentUser && onLogout ? (
              <button
                type="button"
                onClick={onLogout}
                aria-label="Cerrar sesión"
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 text-xs font-medium text-slate-300 transition-colors hover:border-rose-500/40 hover:bg-rose-950/40 hover:text-rose-200"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Salir</span>
              </button>
            ) : null}
          </div>
        </div>
      </header>

      {/* Menú móvil nativo con Popover API (+ fallback seguro si falta soporte) */}
      <nav
        id="mobile-nav-popover"
        ref={mobileMenuRef}
        aria-label="Navegación móvil"
        {...({ popover: "auto" } as Record<string, string>)}
        className={`mobile-nav-popover lg:hidden ${
          mobileFallbackOpen ? ":popover-open block" : ""
        }`}
      >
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
                  onClick={() => handleSelectView(item.id)}
                  className={`flex min-h-10 w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm transition-colors ${
                    isActive
                      ? "border-sky-500/40 bg-sky-500/15 font-medium text-sky-200"
                      : isLocked || !onNavigate
                        ? "cursor-not-allowed border-transparent text-slate-500 opacity-65"
                        : "border-transparent text-slate-200 hover:bg-slate-800/80"
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon
                      className={`h-4 w-4 shrink-0 ${
                        isActive ? "text-sky-400" : "text-slate-400"
                      }`}
                      aria-hidden="true"
                    />
                    <span>{item.label}</span>
                  </span>
                  {isLocked ? (
                    <Lock className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
                  ) : isActive ? (
                    <span className="h-2 w-2 rounded-full bg-sky-400" aria-hidden="true" />
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="mx-auto flex w-full max-w-[1440px] flex-1 gap-4 px-4 py-5 sm:px-6">
        <aside
          className={`hidden shrink-0 transition-[width] duration-200 lg:flex lg:flex-col ${
            isSidebarExpanded ? "w-56" : "w-16"
          }`}
        >
          <div className="sticky top-[68px] rounded-xl border border-slate-800 bg-[#111827] p-2">
            <nav aria-label="Navegación principal">
              <ul className="space-y-1">
                {NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeView === item.id;
                  const isLocked = Boolean(item.restrictedForTaller && isTaller);
                  const tooltip = isLocked
                    ? `${item.label} (Solo Perito / Antifraude)`
                    : item.label;

                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        disabled={!onNavigate || isLocked}
                        aria-label={item.label}
                        title={tooltip}
                        aria-current={isActive ? "page" : undefined}
                        onClick={() => handleSelectView(item.id)}
                        className={`relative flex min-h-11 items-center rounded-lg border transition-colors ${
                          isSidebarExpanded
                            ? "w-full justify-between px-3 py-2 text-left text-sm"
                            : "mx-auto w-11 justify-center"
                        } ${
                          isActive
                            ? "border-sky-500/40 bg-sky-500/15 font-medium text-sky-200"
                            : isLocked || !onNavigate
                              ? "cursor-not-allowed border-transparent text-slate-500 opacity-60"
                              : "border-transparent text-slate-300 hover:border-slate-800 hover:bg-slate-800/70 hover:text-white"
                        }`}
                      >
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className="absolute inset-y-2 left-0 w-[3px] rounded-r bg-sky-400"
                          />
                        ) : null}

                        <span className="flex min-w-0 items-center gap-2.5">
                          <Icon
                            className={`h-[18px] w-[18px] shrink-0 ${
                              isActive ? "text-sky-400" : "text-slate-400"
                            }`}
                            aria-hidden="true"
                          />
                          {isSidebarExpanded ? (
                            <span className="truncate">{item.label}</span>
                          ) : null}
                        </span>

                        {isSidebarExpanded && isLocked ? (
                          <Lock
                            className="h-3.5 w-3.5 shrink-0 text-slate-500"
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
          className="min-w-0 flex-1 space-y-5 focus:outline-none"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
