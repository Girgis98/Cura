"use client";

import { createContext, useContext, useMemo, useState } from "react";

import type { PublicUser } from "@/lib/types";

interface AuthSession {
  accessToken: string;
  user: PublicUser;
}

interface AuthContextValue {
  session: AuthSession | null;
  signIn: (accessToken: string, user: PublicUser) => void;
  signOut: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      signIn: (accessToken, user) => setSession({ accessToken, user }),
      signOut: () => setSession(null)
    }),
    [session]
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

