import { useCallback, useEffect, useRef, useState } from "react";

import { ApiClientError, checkApiHealth } from "./api/client";
import { AppShell, type ApiConnectionPhase } from "./components/AppShell";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { AdjusterConsolePage } from "./pages/AdjusterConsolePage";
import { ClaimsListPage } from "./pages/ClaimsListPage";
import { LoginPage } from "./pages/LoginPage";
import { MobileCapturePage } from "./pages/MobileCapturePage";
import { SystemHealthPage } from "./pages/SystemHealthPage";
import type { AppView, HealthProbeResult } from "./types/domain";

function AuthenticatedWorkspace() {
  const { user, isBootstrapping, logout } = useAuth();
  const [activeView, setActiveView] = useState<AppView>("claims-inbox");
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null);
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

  const handleOpenConsole = useCallback((claimId: string) => {
    setSelectedClaimId(claimId);
    setActiveView("adjuster-console");
  }, []);

  const handleOpenCapture = useCallback((claimId?: string) => {
    setSelectedClaimId(claimId ?? null);
    setActiveView("mobile-capture");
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
      httpStatus={probe?.httpStatus ?? (error?.status || null)}
      latencyMs={probe?.latencyMs ?? null}
      llmBackend={health?.llm_backend ?? null}
      isLoading={isLoading}
      onRefresh={() => void runHealthProbe()}
      onCancel={handleCancelProbe}
      activeView={activeView}
      onNavigate={setActiveView}
      currentUser={user}
      onLogout={() => {
        logout();
        setSelectedClaimId(null);
        setActiveView("claims-inbox");
      }}
    >
      {activeView === "claims-inbox" ? (
        <ClaimsListPage
          userRole={user.rol}
          onOpenConsole={handleOpenConsole}
          onOpenCapture={handleOpenCapture}
        />
      ) : activeView === "mobile-capture" ? (
        <MobileCapturePage
          userRole={user.rol}
          initialClaimId={selectedClaimId}
          onOpenConsole={handleOpenConsole}
          onBackToInbox={() => setActiveView("claims-inbox")}
        />
      ) : activeView === "adjuster-console" ? (
        <AdjusterConsolePage
          userRole={user.rol}
          initialClaimId={selectedClaimId}
          onSelectClaimId={setSelectedClaimId}
          onBackToInbox={() => setActiveView("claims-inbox")}
        />
      ) : activeView === "system-health" ? (
        <SystemHealthPage
          probe={probe}
          error={error}
          connectionPhase={connectionPhase}
          onRetry={() => void runHealthProbe()}
        />
      ) : (
        <section className="rounded-xl border border-slate-800 bg-[#111827] p-6 text-sm text-slate-300">
          <p className="font-semibold text-white">
            Módulo en construcción progresiva ({activeView})
          </p>
        </section>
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
