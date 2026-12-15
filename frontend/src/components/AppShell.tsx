import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Activity,
  BarChart3,
  Camera,
  Car,
  ClipboardCheck,
  FileSearch,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ShieldCheck,
  SlidersHorizontal,
  UserCheck,
  X,
} from "lucide-react";

import {
  ROLE_LABELS,
  type AppView,
  type AuthenticatedUserResponse,
  type UserRole,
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
  tallerLabel?: string;
  icon: typeof Activity;
  allowedRoles: UserRole[];
}

const SIDEBAR_STORAGE_KEY = "visio_sidebar_expanded";

const NAV_ITEMS: NavItem[] = [
  {
    id: "claims-inbox",
    label: "Siniestros",
    icon: ClipboardCheck,
    allowedRoles: ["TALLER", "PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
  {
    id: "vehicles-registry",
    label: "Vehículos",
    icon: Car,
    allowedRoles: ["TALLER", "PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
  {
    id: "mobile-capture",
    label: "Nueva auditoría",
    tallerLabel: "Nuevo siniestro",
    icon: Camera,
    allowedRoles: ["TALLER", "PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
  {
    id: "adjuster-console",
    label: "Consola Perito",
    tallerLabel: "Seguimiento",
    icon: FileSearch,
    allowedRoles: ["TALLER", "PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
  {
    id: "finops-dashboard",
    label: "FinOps",
    icon: BarChart3,
    allowedRoles: ["PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
  {
    id: "admin-catalog",
    label: "Catálogos",
    icon: SlidersHorizontal,
    allowedRoles: ["PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
  {
    id: "system-health",
    label: "Sistema",
    icon: Activity,
    allowedRoles: ["TALLER", "PERITO_AUDITOR", "GERENTE_ANTIFRAUDE"],
  },
];

function getRoleHeaderBadgeClasses(role: UserRole): string {
  switch (role) {
    case "GERENTE_ANTIFRAUDE":
      return "bg-rose-500/20 text-rose-200 border border-rose-500/40";
    case "PERITO_AUDITOR":
      return "bg-sky-500/15 text-sky-200 border border-sky-500/35";
    case "TALLER":
      return "bg-amber-500/20 text-amber-200 border border-amber-500/40";
  }
}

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
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const mobileDrawerRef = useRef<HTMLDialogElement | null>(null);
  const mobileScrollerRef = useRef<HTMLDivElement | null>(null);
  const mobileSheetRef = useRef<HTMLDivElement | null>(null);
  const isDrawerOpeningRef = useRef(false);

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_STORAGE_KEY, String(isSidebarExpanded));
    } catch {
      // Ignorar si almacenamiento bloqueado
    }
  }, [isSidebarExpanded]);

  const badge = getStatusDot(connectionPhase);
  const isTaller = currentUser?.rol === "TALLER";
  const visibleNavItems = NAV_ITEMS.filter((item) =>
    currentUser ? item.allowedRoles.includes(currentUser.rol) : true,
  );
  const resolveItemLabel = (item: NavItem) =>
    isTaller && item.tallerLabel ? item.tallerLabel : item.label;
  const activeItem = visibleNavItems.find((item) => item.id === activeView);

  const openMobileDrawer = useCallback(async () => {
    const drawer = mobileDrawerRef.current;
    const scroller = mobileScrollerRef.current;
    if (!drawer || !scroller || drawer.open) {
      return;
    }

    isDrawerOpeningRef.current = true;
    drawer.showModal();

    if (!window.CSS?.supports?.("scroll-initial-target", "nearest")) {
      scroller.scrollTo({ left: scroller.offsetWidth, behavior: "instant" });
      await new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      );
      if (!drawer.open) {
        return;
      }
    }

    scroller.scrollTo({ left: 0, behavior: "auto" });
  }, []);

  const closeMobileDrawer = useCallback(() => {
    const drawer = mobileDrawerRef.current;
    const scroller = mobileScrollerRef.current;
    const sheet = mobileSheetRef.current;
    if (!drawer || !scroller || !sheet || !drawer.open) {
      return;
    }

    isDrawerOpeningRef.current = false;
    if (sheet.offsetWidth > 0 && scroller.scrollLeft < sheet.offsetWidth - 1) {
      scroller.scrollTo({ left: scroller.offsetWidth, behavior: "auto" });
      return;
    }

    drawer.close();
    setIsMobileMenuOpen(false);
  }, []);

  useEffect(() => {
    const drawer = mobileDrawerRef.current;
    const scroller = mobileScrollerRef.current;
    const sheet = mobileSheetRef.current;
    if (!drawer || !scroller || !sheet) {
      return;
    }

    const visibleThreshold = 1 / Math.max(window.innerWidth, 1);
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (!entry) {
          return;
        }
        if (entry.intersectionRatio >= 0.98) {
          isDrawerOpeningRef.current = false;
          setIsMobileMenuOpen(true);
        } else if (
          drawer.open &&
          !isDrawerOpeningRef.current &&
          entry.intersectionRatio < visibleThreshold
        ) {
          drawer.close();
          setIsMobileMenuOpen(false);
        }
      },
      { root: drawer, threshold: [visibleThreshold, 0.98] },
    );
    observer.observe(sheet);

    const handleCancel = (event: Event) => {
      if (event.cancelable) {
        event.preventDefault();
        closeMobileDrawer();
      }
    };
    const handleClose = () => {
      isDrawerOpeningRef.current = false;
      setIsMobileMenuOpen(false);
    };

    drawer.addEventListener("cancel", handleCancel);
    drawer.addEventListener("close", handleClose);

    let handleScroll: (() => void) | null = null;
    if (!window.CSS?.supports?.("animation-timeline: scroll()")) {
      handleScroll = () => {
        const ratio =
          sheet.offsetWidth > 0
            ? Math.max(0, Math.min(1, 1 - scroller.scrollLeft / sheet.offsetWidth))
            : 0;
        drawer.style.setProperty("--drawer-backdrop", String(ratio));
      };
      scroller.addEventListener("scroll", handleScroll, { passive: true });
    }

    const desktopMedia = window.matchMedia("(min-width: 1024px)");
    const handleDesktopChange = (event: MediaQueryListEvent) => {
      if (event.matches && drawer.open) {
        drawer.close();
      }
    };
    desktopMedia.addEventListener("change", handleDesktopChange);

    return () => {
      observer.disconnect();
      drawer.removeEventListener("cancel", handleCancel);
      drawer.removeEventListener("close", handleClose);
      if (handleScroll) {
        scroller.removeEventListener("scroll", handleScroll);
      }
      desktopMedia.removeEventListener("change", handleDesktopChange);
    };
  }, [closeMobileDrawer]);

  const handleSelectView = (view: AppView) => {
    onNavigate?.(view);
    closeMobileDrawer();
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
              onClick={() => void openMobileDrawer()}
              aria-label="Abrir navegación"
              aria-controls="mobile-nav-drawer"
              aria-expanded={isMobileMenuOpen}
              className="inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/80 text-slate-200 transition-colors hover:bg-slate-800 lg:hidden"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>

            <div className="flex min-w-0 items-center gap-2">
              <button
                type="button"
                disabled={!onNavigate}
                onClick={() => handleSelectView("claims-inbox")}
                aria-label="Ir a Siniestros"
                title="Ir a Siniestros"
                className="inline-flex min-w-0 cursor-pointer items-center gap-2 rounded-md text-left transition-opacity hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 disabled:cursor-default"
              >
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-sky-500/30 bg-sky-500/10 text-sky-400">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </div>
                <span className="truncate text-sm font-semibold tracking-tight text-slate-100">
                  VisioPeritaje IA
                </span>
              </button>
              {activeItem ? (
                <span className="hidden items-center gap-2 text-xs text-slate-400 sm:inline-flex">
                  <span aria-hidden="true" className="text-slate-600">
                    /
                  </span>
                  <span className="truncate font-medium text-slate-300">
                    {resolveItemLabel(activeItem)}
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
                <span
                  className={`hidden rounded px-1.5 py-0.5 text-[10px] font-semibold md:inline ${getRoleHeaderBadgeClasses(currentUser.rol)}`}
                >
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

      {/* Drawer lateral móvil deslizable desde el costado con <dialog> + scroll-snap */}
      <dialog
        id="mobile-nav-drawer"
        ref={mobileDrawerRef}
        aria-label="Navegación móvil"
        onClick={(event) => {
          if (
            mobileSheetRef.current &&
            !mobileSheetRef.current.contains(event.target as Node)
          ) {
            closeMobileDrawer();
          }
        }}
        className="mobile-drawer lg:hidden"
      >
        <div ref={mobileScrollerRef} className="mobile-drawer-scroller">
          <div ref={mobileSheetRef} className="mobile-drawer-sheet">
            <div className="flex items-center justify-between border-b border-slate-800 px-3 py-3">
              <button
                type="button"
                disabled={!onNavigate}
                onClick={() => handleSelectView("claims-inbox")}
                aria-label="Ir a Siniestros"
                title="Ir a Siniestros"
                className="inline-flex min-w-0 cursor-pointer items-center gap-2 rounded-md text-left transition-opacity hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 disabled:cursor-default"
              >
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-sky-500/30 bg-sky-500/10 text-sky-400">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </div>
                <span className="truncate text-sm font-semibold tracking-tight text-slate-100">
                  VisioPeritaje IA
                </span>
              </button>

              <button
                type="button"
                autoFocus
                onClick={closeMobileDrawer}
                aria-label="Cerrar menú lateral"
                title="Cerrar menú"
                className="inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/80 text-slate-300 transition-colors hover:border-slate-600 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <nav aria-label="Navegación móvil" className="flex-1 p-2">
              <ul className="space-y-1">
                {visibleNavItems.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeView === item.id;
                  const itemLabel = resolveItemLabel(item);
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        disabled={!onNavigate}
                        aria-current={isActive ? "page" : undefined}
                        onClick={() => handleSelectView(item.id)}
                        className={`flex min-h-10 w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm transition-colors ${
                          isActive
                            ? "cursor-pointer border-sky-500/40 bg-sky-500/15 font-medium text-sky-200"
                            : !onNavigate
                              ? "cursor-not-allowed border-transparent text-slate-500 opacity-65"
                              : "cursor-pointer border-transparent text-slate-200 hover:bg-slate-800/80"
                        }`}
                      >
                        <span className="flex items-center gap-2.5">
                          <Icon
                            className={`h-4 w-4 shrink-0 ${
                              isActive ? "text-sky-400" : "text-slate-400"
                            }`}
                            aria-hidden="true"
                          />
                          <span>{itemLabel}</span>
                        </span>
                        {isActive ? (
                          <span className="h-2 w-2 rounded-full bg-sky-400" aria-hidden="true" />
                        ) : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>
          </div>
        </div>
      </dialog>

      <div className="mx-auto flex w-full max-w-[1440px] flex-1 gap-4 px-4 py-5 sm:px-6">
        <aside
          className={`hidden shrink-0 transition-[width] duration-200 ease-in-out lg:flex lg:flex-col ${
            isSidebarExpanded ? "w-56" : "w-16"
          }`}
        >
          <div className="sticky top-[68px] overflow-hidden rounded-xl border border-slate-800 bg-[#111827] p-2">
            <div className="mb-2 border-b border-slate-800/80 pb-2">
              <button
                type="button"
                onClick={() => setIsSidebarExpanded((prev) => !prev)}
                aria-expanded={isSidebarExpanded}
                aria-controls="sidebar-nav"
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
                className="flex min-h-10 w-full cursor-pointer items-center gap-2.5 overflow-hidden rounded-lg border border-transparent px-[13px] py-2 text-left text-xs font-medium text-slate-400 transition-colors hover:border-slate-800 hover:bg-slate-800/70 hover:text-white"
              >
                {isSidebarExpanded ? (
                  <PanelLeftClose
                    className="h-[18px] w-[18px] shrink-0"
                    aria-hidden="true"
                  />
                ) : (
                  <PanelLeftOpen
                    className="h-[18px] w-[18px] shrink-0"
                    aria-hidden="true"
                  />
                )}
                <span
                  aria-hidden={!isSidebarExpanded}
                  className={`truncate whitespace-nowrap transition-opacity duration-200 ease-in-out ${
                    isSidebarExpanded ? "opacity-100" : "opacity-0"
                  }`}
                >
                  Colapsar
                </span>
              </button>
            </div>
            <nav id="sidebar-nav" aria-label="Navegación principal">
              <ul className="space-y-1">
                {visibleNavItems.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeView === item.id;
                  const itemLabel = resolveItemLabel(item);

                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        disabled={!onNavigate}
                        aria-label={itemLabel}
                        title={itemLabel}
                        aria-current={isActive ? "page" : undefined}
                        onClick={() => handleSelectView(item.id)}
                        className={`relative flex min-h-11 w-full items-center gap-2.5 overflow-hidden rounded-lg border px-[13px] py-2 text-left text-sm transition-colors ${
                          isActive
                            ? "cursor-pointer border-sky-500/40 bg-sky-500/15 font-medium text-sky-200"
                            : !onNavigate
                              ? "cursor-not-allowed border-transparent text-slate-500 opacity-60"
                              : "cursor-pointer border-transparent text-slate-300 hover:border-slate-800 hover:bg-slate-800/70 hover:text-white"
                        }`}
                      >
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className="absolute inset-y-2 left-0 w-[3px] rounded-r bg-sky-400"
                          />
                        ) : null}

                        <Icon
                          className={`h-[18px] w-[18px] shrink-0 ${
                            isActive ? "text-sky-400" : "text-slate-400"
                          }`}
                          aria-hidden="true"
                        />
                        <span
                          aria-hidden={!isSidebarExpanded}
                          className={`min-w-0 flex-1 truncate whitespace-nowrap transition-opacity duration-200 ease-in-out ${
                            isSidebarExpanded ? "opacity-100" : "opacity-0"
                          }`}
                        >
                          {itemLabel}
                        </span>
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
