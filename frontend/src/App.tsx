import { useCallback, useEffect, useRef, useState } from "react";

import { ApiClientError, checkApiHealth } from "./api/client";
import { AppShell, type ApiConnectionPhase } from "./components/AppShell";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { AdjusterConsolePage } from "./pages/AdjusterConsolePage";
import { AdminCatalogPage } from "./pages/AdminCatalogPage";
import { ClaimsListPage } from "./pages/ClaimsListPage";
import { FinOpsDashboardPage } from "./pages/FinOpsDashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { MobileCapturePage } from "./pages/MobileCapturePage";
import { SystemHealthPage } from "./pages/SystemHealthPage";
import { VehiclesPage } from "./pages/VehiclesPage";
import type { AppView, HealthProbeResult } from "./types/domain";

function AuthenticatedWorkspace() {
  const { user, isBootstrapping, logout } = useAuth();
  const [activeView, setActiveView] = useState<AppView>("claims-inbox");
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null);
  const [captureClaimId, setCaptureClaimId] = useState<string | null>(null);
  const [captureVehiclePatente, setCaptureVehiclePatente] = useState<
    string | null
  >(null);
  const [captureSessionKey, setCaptureSessionKey] = useState<number>(0);
  const [probe, setProbe] = useState<HealthProbeResult | null>(null);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const activeControllerRef = useRef<AbortController | null>(null);

  const runHealthProbe = useCallback(async () => {
    activeControllerRef.current?.abort();
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setIsLoading(true);
    setError(null);

    try {
      const result = await checkApiHealth(controller.signal);
      if (activeControllerRef.current === controller) {
        setProbe(result);
        setError(null);
      }
    } catch (err) {
      if (activeControllerRef.current === controller) {
        if (err instanceof ApiClientError) {
          setError(err);
        } else {
          setError(
            new ApiClientError(
              "Error inesperado al verificar la disponibilidad del servidor.",
              { code: "UNKNOWN_ERROR" },
            ),
          );
        }
      }
    } finally {
      if (activeControllerRef.current === controller) {
        setIsLoading(false);
        activeControllerRef.current = null;
      }
    }
  }, []);

  const handleCancelProbe = useCallback(() => {
    activeControllerRef.current?.abort();
  }, []);

  useEffect(() => {
    void runHealthProbe();
    return () => {
      activeControllerRef.current?.abort();
    };
  }, [runHealthProbe]);

  useEffect(() => {
    if (!user) {
      return;
    }
    if (
      (user.rol === "GERENTE_ANTIFRAUDE" && activeView === "mobile-capture") ||
      (user.rol === "TALLER" &&
        (activeView === "finops-dashboard" || activeView === "admin-catalog"))
    ) {
      setActiveView("claims-inbox");
    }
  }, [user, activeView]);

  const handleOpenConsole = useCallback((claimId: string) => {
    setSelectedClaimId(claimId);
    setActiveView("adjuster-console");
  }, []);

  const handleOpenCapture = useCallback((claimId?: string) => {
    setCaptureClaimId(claimId ?? null);
    setCaptureVehiclePatente(null);
    setCaptureSessionKey((prev) => prev + 1);
    setActiveView("mobile-capture");
  }, []);

  const handleStartClaimForVehicle = useCallback((patente: string) => {
    setCaptureClaimId(null);
    setCaptureVehiclePatente(patente);
    setCaptureSessionKey((prev) => prev + 1);
    setActiveView("mobile-capture");
  }, []);

  const handleNavigate = useCallback((view: AppView) => {
    if (view === "mobile-capture") {
      setCaptureClaimId(null);
      setCaptureVehiclePatente(null);
      setCaptureSessionKey((prev) => prev + 1);
    }
    setActiveView(view);
  }, []);

  const health = probe?.data ?? null;

  let connectionPhase: ApiConnectionPhase = "checking";
  if (isLoading && !health && !error) {
    connectionPhase = "checking";
  } else if (error) {
    connectionPhase = "disconnected";
  } else if (health) {
    connectionPhase =
      health.status === "ok" && health.postgres_pgvector && health.redis
        ? "connected"
        : "degraded";
  }

  if (isBootstrapping) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0b1120] text-sm text-slate-300">
        Verificando sesión JWT multi-tenant…
      </div>
    );
  }

  if (!user) {
    return (
      <LoginPage
        healthProbe={probe}
        healthError={error}
        isHealthLoading={isLoading}
        onRefreshHealth={() => void runHealthProbe()}
      />
    );
  }

  return (
    <AppShell
      connectionPhase={connectionPhase}
      isLoading={isLoading}
      onCancel={handleCancelProbe}
      activeView={activeView}
      onNavigate={handleNavigate}
      currentUser={user}
      onLogout={() => {
        logout();
        setSelectedClaimId(null);
        setCaptureClaimId(null);
        setCaptureVehiclePatente(null);
        setActiveView("claims-inbox");
      }}
    >
      {activeView === "claims-inbox" ? (
        <ClaimsListPage
          userRole={user.rol}
          onOpenConsole={handleOpenConsole}
          onOpenCapture={handleOpenCapture}
        />
      ) : activeView === "vehicles-registry" ? (
        <VehiclesPage
          userRole={user.rol}
          onStartClaimForVehicle={handleStartClaimForVehicle}
        />
      ) : activeView === "mobile-capture" ? (
        user.rol === "GERENTE_ANTIFRAUDE" ? (
          <div className="space-y-3 rounded-xl border border-amber-500/35 bg-amber-500/10 p-6 text-sm text-amber-200">
            <p>
              Acceso restringido: la carga de nuevos siniestros y presupuestos
              está habilitada únicamente para Taller Homologado y Perito Auditor.
            </p>
            <button
              type="button"
              onClick={() => setActiveView("claims-inbox")}
              className="rounded-lg border border-amber-400/40 bg-amber-500/20 px-3 py-1.5 text-xs font-semibold text-amber-100 hover:bg-amber-500/30"
            >
              Volver a Siniestros
            </button>
          </div>
        ) : (
          <MobileCapturePage
            key={captureSessionKey}
            userRole={user.rol}
            initialClaimId={captureClaimId}
            initialPatente={captureVehiclePatente}
            onOpenConsole={handleOpenConsole}
            onBackToInbox={() => setActiveView("claims-inbox")}
          />
        )
      ) : activeView === "adjuster-console" ? (
        <AdjusterConsolePage
          userRole={user.rol}
          initialClaimId={selectedClaimId}
          onSelectClaimId={setSelectedClaimId}
          onBackToInbox={() => setActiveView("claims-inbox")}
        />
      ) : activeView === "finops-dashboard" ? (
        user.rol === "TALLER" ? (
          <div className="space-y-3 rounded-xl border border-amber-500/35 bg-amber-500/10 p-6 text-sm text-amber-200">
            <p>
              Acceso restringido: el tablero FinOps y antifraude está disponible
              únicamente para Perito Auditor y Gerencia Antifraude.
            </p>
            <button
              type="button"
              onClick={() => setActiveView("claims-inbox")}
              className="rounded-lg border border-amber-400/40 bg-amber-500/20 px-3 py-1.5 text-xs font-semibold text-amber-100 hover:bg-amber-500/30"
            >
              Volver a Siniestros
            </button>
          </div>
        ) : (
          <FinOpsDashboardPage
            userRole={user.rol}
            onOpenConsole={handleOpenConsole}
          />
        )
      ) : activeView === "admin-catalog" ? (
        user.rol === "TALLER" ? (
          <div className="space-y-3 rounded-xl border border-amber-500/35 bg-amber-500/10 p-6 text-sm text-amber-200">
            <p>
              Acceso restringido: los catálogos oficiales CESVI, OEM y usuarios
              están disponibles únicamente para Perito Auditor y Gerencia
              Antifraude.
            </p>
            <button
              type="button"
              onClick={() => setActiveView("claims-inbox")}
              className="rounded-lg border border-amber-400/40 bg-amber-500/20 px-3 py-1.5 text-xs font-semibold text-amber-100 hover:bg-amber-500/30"
            >
              Volver a Siniestros
            </button>
          </div>
        ) : (
          <AdminCatalogPage currentUser={user} />
        )
      ) : (
        <SystemHealthPage
          probe={probe}
          error={error}
          connectionPhase={connectionPhase}
          isLoading={isLoading}
          onRetry={() => void runHealthProbe()}
        />
      )}
    </AppShell>
  );
}

export function App() {
  return (
    <AuthProvider>
      <AuthenticatedWorkspace />
    </AuthProvider>
  );
}

export default App;
