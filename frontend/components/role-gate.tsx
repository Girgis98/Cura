"use client";

import Link from "next/link";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import type { UserRole } from "@/lib/contracts/auth";

export function RoleGate({
  allowedRoles,
  children
}: {
  allowedRoles: UserRole[];
  children: React.ReactNode;
}) {
  const { session } = useAuth();

  if (!session) {
    return (
      <section className="cura-empty">
        <h2 className="font-display text-xl font-semibold text-ink">Sign in to view this workspace</h2>
        <p className="mt-2 text-sm text-ink-muted">
          This screen is a convenience guard. FastAPI remains the authorization boundary.
        </p>
        <Button asChild className="mt-4">
          <Link href="/login">Sign in</Link>
        </Button>
      </section>
    );
  }

  if (!allowedRoles.includes(session.user.role)) {
    return (
      <section className="cura-alert-warning rounded-2xl p-8 text-center shadow-panel">
        <h2 className="font-display text-xl font-semibold text-ink">This role cannot access this workspace</h2>
        <p className="mt-2 text-sm text-ink-muted">
          Sign in with an authorized demo account to continue.
        </p>
      </section>
    );
  }

  return <>{children}</>;
}
