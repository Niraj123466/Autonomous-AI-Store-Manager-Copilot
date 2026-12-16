import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import * as authApi from "../api/auth";
import {
  clearStoredTokens,
  getStoredTokens,
  registerSessionExpiredHandler,
  setStoredTokens,
} from "../api/client";
import type { UserSummary } from "../types/api";

interface AuthContextValue {
  user: UserSummary | null;
  status: "loading" | "authenticated" | "unauthenticated";
  sessionMessage: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: (allSessions?: boolean) => Promise<void>;
  clearSessionMessage: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserSummary | null>(null);
  const [status, setStatus] = useState<"loading" | "authenticated" | "unauthenticated">("loading");
  const [sessionMessage, setSessionMessage] = useState<string | null>(null);

  const handleSessionExpired = useCallback(() => {
    clearStoredTokens();
    setUser(null);
    setStatus("unauthenticated");
    setSessionMessage("Your session has expired or was revoked. Please sign in again.");
  }, []);

  useEffect(() => {
    registerSessionExpiredHandler(handleSessionExpired);
  }, [handleSessionExpired]);

  useEffect(() => {
    const { accessToken } = getStoredTokens();
    if (!accessToken) {
      setStatus("unauthenticated");
      return;
    }

    let cancelled = false;
    authApi
      .getMe()
      .then((me) => {
        if (!cancelled) {
          setUser(me);
          setStatus("authenticated");
        }
      })
      .catch(() => {
        if (!cancelled) {
          clearStoredTokens();
          setUser(null);
          setStatus("unauthenticated");
        }
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const resp = await authApi.login(email, password);
    setStoredTokens(resp.access_token, resp.refresh_token);
    setUser(resp.user);
    setStatus("authenticated");
    setSessionMessage(null);
  }, []);

  const signOut = useCallback(async (allSessions = false) => {
    try {
      await authApi.logout(allSessions);
    } catch {
      // Clear local session regardless of server logout response
    } finally {
      clearStoredTokens();
      sessionStorage.removeItem("asm_active_store_id");
      setUser(null);
      setStatus("unauthenticated");
    }
  }, []);

  const clearSessionMessage = useCallback(() => setSessionMessage(null), []);

  return (
    <AuthContext.Provider
      value={{ user, status, sessionMessage, signIn, signOut, clearSessionMessage }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}

