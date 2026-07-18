"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { AUTH_SESSION_INVALID_EVENT, apiRequest, isApiError } from "@/lib/api";
import type { PublicUser } from "@/lib/contracts/auth";

interface AuthSession {
  accessToken: string;
  user: PublicUser;
  expiresAt: number;
}

type StoredAuthSession = AuthSession;

interface AuthContextValue {
  session: AuthSession | null;
  signIn: (accessToken: string, user: PublicUser, expiresInSeconds: number) => void;
  signOut: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);
const SESSION_STORAGE_KEY = "cura.auth.session.v1";
const userRoles = new Set(["patient", "agent", "moderator", "review_agent", "admin"]);
const userStatuses = new Set(["active", "disabled"]);

function isStoredSession(value: unknown): value is StoredAuthSession {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Partial<StoredAuthSession>;
  const user = candidate.user;
  return (
    typeof candidate.accessToken === "string" &&
    candidate.accessToken.length > 0 &&
    typeof candidate.expiresAt === "number" &&
    Number.isFinite(candidate.expiresAt) &&
    candidate.expiresAt > Date.now() &&
    user !== undefined &&
    typeof user.id === "string" &&
    typeof user.email === "string" &&
    typeof user.display_name === "string" &&
    typeof user.created_at === "string" &&
    userRoles.has(user.role) &&
    userStatuses.has(user.status)
  );
}

function readStoredSession(): StoredAuthSession | null {
  try {
    const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (isStoredSession(parsed)) {
      return parsed;
    }
  } catch {
    // Storage may be unavailable or may contain a stale/corrupt value.
  }
  clearStoredSession();
  return null;
}

function writeStoredSession(session: StoredAuthSession): void {
  try {
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
  } catch {
    // The in-memory session can still serve the current tab if storage is
    // unavailable; do not make a successful sign-in fail for that reason.
  }
}

function clearStoredSession(): void {
  try {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Best-effort cleanup for browsers that disable storage.
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);

  const signOut = useCallback(() => {
    clearStoredSession();
    setSession(null);
  }, []);

  const signIn = useCallback(
    (accessToken: string, user: PublicUser, expiresInSeconds: number) => {
      const lifetimeMilliseconds = Math.floor(expiresInSeconds * 1_000);
      if (!Number.isFinite(lifetimeMilliseconds) || lifetimeMilliseconds <= 0) {
        signOut();
        return;
      }
      const stored: StoredAuthSession = {
        accessToken,
        user,
        expiresAt: Date.now() + lifetimeMilliseconds
      };
      writeStoredSession(stored);
      setSession(stored);
    },
    [signOut]
  );

  useEffect(() => {
    function clearInvalidSession() {
      signOut();
    }
    window.addEventListener(AUTH_SESSION_INVALID_EVENT, clearInvalidSession);
    return () => window.removeEventListener(AUTH_SESSION_INVALID_EVENT, clearInvalidSession);
  }, [signOut]);

  useEffect(() => {
    const restored = readStoredSession();
    if (!restored) {
      return;
    }

    let active = true;
    setSession(restored);
    void apiRequest<PublicUser>("/auth/me", { accessToken: restored.accessToken })
      .then((user) => {
        if (!active) {
          return;
        }
        const refreshed: StoredAuthSession = { ...restored, user };
        writeStoredSession(refreshed);
        setSession(refreshed);
      })
      .catch((error: unknown) => {
        if (active && isApiError(error) && error.status === 401) {
          signOut();
        }
      });
    return () => {
      active = false;
    };
  }, [signOut]);

  useEffect(() => {
    if (!session) {
      return;
    }
    const millisecondsRemaining = session.expiresAt - Date.now();
    if (millisecondsRemaining <= 0) {
      signOut();
      return;
    }
    const timeoutId = window.setTimeout(signOut, millisecondsRemaining);
    return () => window.clearTimeout(timeoutId);
  }, [session, signOut]);

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      signIn,
      signOut
    }),
    [session, signIn, signOut]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return context;
}
