import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  Camera,
  Eye,
  EyeOff,
  FileSearch,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";

import { ApiClientError } from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import { useAuth } from "../context/AuthContext";
import type { HealthProbeResult, UserRole } from "../types/domain";

const SHOW_DEMO_LOGIN = import.meta.env.VITE_ENABLE_DEMO_LOGIN !== "false";

interface DemoAccountCard {
  rol: UserRole;
  title: string;
  shortRole: string;
  email: string;
  password: string;
  badgeClass: string;
  icon: typeof FileSearch;
}

const DEMO_ACCOUNTS: DemoAccountCard[] = [
  {
    rol: "PERITO_AUDITOR",
    title: "Perito Auditor Senior",
    shortRole: "Perito",
    email: "perito@visioperitaje.ar",
    password: "Perito2026!",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-300",
    icon: FileSearch,
  },
  {
    rol: "TALLER",
    title: "Taller Homologado Central",
    shortRole: "Taller",
    email: "taller@redhomologada.ar",
    password: "Taller2026!",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    icon: Camera,
  },
  {
    rol: "GERENTE_ANTIFRAUDE",
    title: "Gerencia Antifraude",
    shortRole: "Antifraude",
    email: "fraude@visioperitaje.ar",
    password: "Fraude2026!",
    badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    icon: ShieldAlert,
  },
];

interface LoginPageProps {
  healthProbe: HealthProbeResult | null;
  healthError: ApiClientError | null;
  isHealthLoading: boolean;
  onRefreshHealth: () => void;
}

export function LoginPage({
  healthProbe,
  healthError,
  isHealthLoading,
  onRefreshHealth,
}: LoginPageProps) {
  const { login, sessionExpiredMessage, clearSessionExpiredMessage } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [activeDemoRole, setActiveDemoRole] = useState<UserRole | null>(null);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [showColdStartHint, setShowColdStartHint] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);

  const health = healthProbe?.data ?? null;
  const isHealthy = Boolean(
    health && health.status === "ok" && health.postgres_pgvector && health.redis,
  );

  useEffect(() => {
    if (!isHealthLoading || health) {
      setShowColdStartHint(false);
      return;
    }
    const timer = window.setTimeout(() => {
      setShowColdStartHint(true);
    }, 4000);
    return () => {
      window.clearTimeout(timer);
    };
  }, [isHealthLoading, health]);

  const performLogin = useCallback(
    async (
      targetEmail: string,
      targetPassword: string,
      demoRole: UserRole | null,
    ) => {
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;

      setIsSubmitting(true);
      setActiveDemoRole(demoRole);
      setError(null);

      try {
        await login(targetEmail, targetPassword, controller.signal);
      } catch (err) {
        if (controllerRef.current === controller) {
          if (err instanceof ApiClientError) {
            setError(err);
          } else {
            setError(
              new ApiClientError(
                "No se pudo completar el inicio de sesión. Intente nuevamente.",
                { code: "LOGIN_ERROR" },
              ),
            );
          }
        }
      } finally {
        if (controllerRef.current === controller) {
          setIsSubmitting(false);
          setActiveDemoRole(null);
          controllerRef.current = null;
        }
      }
    },
    [login],
  );

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void performLogin(email, password, null);
  };

  const handleDemoLogin = (account: DemoAccountCard) => {
    setEmail(account.email);
    setPassword(account.password);
    void performLogin(account.email, account.password, account.rol);
  };

  const handleCancel = () => {
    controllerRef.current?.abort();
  };

  return (
    <div className="flex min-h-screen flex-col justify-between bg-[#0b1120] px-4 py-8 text-slate-100 sm:px-6">
      <div className="mx-auto flex w-full max-w-4xl flex-1 flex-col justify-center gap-6">
        <div className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-sky-500/35 bg-sky-500/15 text-sky-400">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-xl font-semibold tracking-tight text-white">
                VisioPeritaje IA
              </h1>
              <p className="text-xs text-slate-400 sm:text-sm">
                Peritaje vehicular y liquidación CESVI
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onRefreshHealth}
            disabled={isHealthLoading}
            className={`inline-flex min-h-8 items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
              isHealthy
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                : healthError
                  ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                  : "border-slate-700 bg-slate-900 text-slate-300"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                isHealthy
                  ? "bg-emerald-400"
                  : healthError
                    ? "bg-rose-400"
                    : "animate-pulse bg-sky-400"
              }`}
              aria-hidden="true"
            />
            <span>
              {isHealthy
                ? "Sistema operativo"
                : healthError
                  ? "Sin conexión"
                  : "Conectando con el servidor…"}
            </span>
          </button>
        </div>

        {showColdStartHint && isHealthLoading && !health ? (
          <p className="text-right text-xs text-slate-400">
            Iniciando servidor en la nube, puede demorar unos segundos…
          </p>
        ) : null}

        {sessionExpiredMessage ? (
          <div
            role="status"
            className="flex items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-200"
          >
            <span>{sessionExpiredMessage}</span>
            <button
              type="button"
              onClick={clearSessionExpiredMessage}
              aria-label="Cerrar aviso de sesión expirada"
              className="rounded p-1 text-amber-300 hover:bg-amber-500/20"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        ) : null}

        <div
          className={
            SHOW_DEMO_LOGIN
              ? "grid grid-cols-1 gap-6 lg:grid-cols-12"
              : "mx-auto w-full max-w-md"
          }
        >
          <section
            aria-labelledby="login-heading"
            className={`rounded-2xl border border-slate-800 bg-[#111827] p-6 shadow-2xl ${
              SHOW_DEMO_LOGIN ? "lg:col-span-6" : ""
            }`}
          >
            <div className="mb-5 flex items-center justify-between gap-2">
              <h2
                id="login-heading"
                className="text-lg font-semibold text-slate-100"
              >
                Iniciar sesión
              </h2>
              <Lock className="h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
            </div>

            {error ? (
              <ErrorAlert
                error={error}
                onDismiss={() => setError(null)}
                className="mb-4"
              />
            ) : null}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label
                  htmlFor="login-email"
                  className="mb-1.5 block text-xs font-medium text-slate-300"
                >
                  Correo corporativo o taller
                </label>
                <input
                  id="login-email"
                  name="email"
                  type="email"
                  autoComplete="username"
                  spellCheck={false}
                  enterKeyHint="next"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="perito@visioperitaje.ar"
                  className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="login-password"
                  className="mb-1.5 block text-xs font-medium text-slate-300"
                >
                  Contraseña
                </label>
                <div className="relative flex items-center">
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    enterKeyHint="done"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••••••"
                    className="w-full rounded-lg border border-slate-700 bg-[#0b1120] py-2.5 pl-3.5 pr-11 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    aria-label={
                      showPassword ? "Ocultar contraseña" : "Mostrar contraseña"
                    }
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute right-1.5 inline-flex h-8 w-8 items-center justify-center rounded-md text-slate-400 transition-colors hover:bg-slate-800 hover:text-slate-200"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="inline-flex min-h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition-colors hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <span>
                    {isSubmitting && !activeDemoRole
                      ? "Ingresando…"
                      : "Ingresar"}
                  </span>
                </button>

                {isSubmitting ? (
                  <button
                    type="button"
                    onClick={handleCancel}
                    className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3.5 py-2 text-xs font-semibold text-rose-200 transition-colors hover:bg-rose-500/25"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                    <span>Cancelar</span>
                  </button>
                ) : null}
              </div>
            </form>
          </section>

          {SHOW_DEMO_LOGIN ? (
            <section
              aria-labelledby="demo-roles-heading"
              className="rounded-2xl border border-slate-800 bg-[#111827] p-6 lg:col-span-6"
            >
              <div className="mb-4 flex items-center justify-between gap-2">
                <div>
                  <h2
                    id="demo-roles-heading"
                    className="text-lg font-semibold text-slate-100"
                  >
                    Acceso rápido demo
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-400">
                    Seleccioná un perfil para probar la plataforma
                  </p>
                </div>
                <Sparkles className="h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
              </div>

              <div className="space-y-2.5">
                {DEMO_ACCOUNTS.map((account) => {
                  const Icon = account.icon;
                  const isThisLoading =
                    isSubmitting && activeDemoRole === account.rol;
                  return (
                    <button
                      key={account.rol}
                      type="button"
                      disabled={isSubmitting}
                      data-testid={`demo-login-${account.rol}`}
                      onClick={() => handleDemoLogin(account)}
                      className="group flex w-full items-center gap-3 rounded-xl border border-slate-800 bg-[#0b1120] px-4 py-3.5 text-left transition-colors hover:border-sky-500/45 hover:bg-slate-900/90 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-900 text-sky-400 group-hover:border-sky-500/40">
                        <Icon className="h-4 w-4" aria-hidden="true" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-sm font-semibold text-slate-100">
                            {account.title}
                          </span>
                          <span
                            className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${account.badgeClass}`}
                          >
                            {isThisLoading ? "Ingresando…" : account.shortRole}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate font-mono text-xs text-sky-300">
                          {account.email}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : null}
        </div>
      </div>

      <footer className="mx-auto mt-8 w-full max-w-4xl border-t border-slate-800/80 pt-4 text-center text-xs text-slate-500">
        VisioPeritaje IA · Gestión de Siniestros Automotor
      </footer>
    </div>
  );
}
