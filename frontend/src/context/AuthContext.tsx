import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  clearAuthToken,
  fetchCurrentUser,
  getAuthToken,
  loginWithCredentials,
  registerUnauthorizedHandler,
  setAuthToken,
} from "../api/client";
import type { AuthenticatedUserResponse } from "../types/domain";

interface AuthContextValue {
  user: AuthenticatedUserResponse | null;
  token: string | null;
  isBootstrapping: boolean;
  sessionExpiredMessage: string | null;
  clearSessionExpiredMessage: () => void;
  login: (
    email: string,
    password: string,
    signal?: AbortSignal,
  ) => Promise<AuthenticatedUserResponse>;
  logout: () => void;
  refreshUser: (signal?: AbortSignal) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => getAuthToken());
  const [user, setUser] = useState<AuthenticatedUserResponse | null>(null);
  const [isBootstrapping, setIsBootstrapping] = useState<boolean>(() =>
    Boolean(getAuthToken()),
  );
  const [sessionExpiredMessage, setSessionExpiredMessage] = useState<
    string | null
  >(null);

  const clearSessionExpiredMessage = useCallback(() => {
    setSessionExpiredMessage(null);
  }, []);

  const logout = useCallback(() => {
    clearAuthToken();
    setToken(null);
    setUser(null);
    setSessionExpiredMessage(null);
  }, []);

  useEffect(() => {
    registerUnauthorizedHandler(() => {
      setToken(null);
      setUser(null);
      setSessionExpiredMessage(
        "Tu sesión expiró. Iniciá sesión nuevamente para continuar.",
      );
    });
    return () => {
      registerUnauthorizedHandler(null);
    };
  }, []);

  const refreshUser = useCallback(
    async (signal?: AbortSignal) => {
      const existingToken = getAuthToken();
      if (!existingToken) {
        setUser(null);
        setToken(null);
        return;
      }
      try {
        const res = await fetchCurrentUser(signal);
        setToken(existingToken);
        setUser(res.data);
      } catch (err) {
        if (signal?.aborted) {
          return;
        }
        clearAuthToken();
        setToken(null);
        setUser(null);
        throw err;
      }
    },
    [],
  );

  useEffect(() => {
    const existingToken = getAuthToken();
    if (!existingToken) {
      setIsBootstrapping(false);
      return;
    }

    const controller = new AbortController();
    setIsBootstrapping(true);

    fetchCurrentUser(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setToken(existingToken);
          setUser(res.data);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          clearAuthToken();
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsBootstrapping(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, []);

  const login = useCallback(
    async (email: string, password: string, signal?: AbortSignal) => {
      const response = await loginWithCredentials(
        { email: email.trim(), password },
        signal,
      );
      setAuthToken(response.data.access_token);
      setToken(response.data.access_token);
      setUser(response.data.user);
      setSessionExpiredMessage(null);
      return response.data.user;
    },
    [],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      isBootstrapping,
      sessionExpiredMessage,
      clearSessionExpiredMessage,
      login,
      logout,
      refreshUser,
    }),
    [
      user,
      token,
      isBootstrapping,
      sessionExpiredMessage,
      clearSessionExpiredMessage,
      login,
      logout,
      refreshUser,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth debe utilizarse dentro de <AuthProvider>.");
  }
  return ctx;
}
