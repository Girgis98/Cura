"use client";

import Link from "next/link";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import type { UserRole } from "@/lib/types";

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
      <section className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
        <h2 className="text-lg font-semibold text-ink">Sign in to view this workspace</h2>
        <p className="mt-2 text-sm text-slate-600">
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
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-8 text-center">
        <h2 className="text-lg font-semibold text-ink">This role cannot access this workspace</h2>
        <p className="mt-2 text-sm text-slate-700">
          Sign in with an authorized demo account to continue.
        </p>
      </section>
    );
  }

  return <>{children}</>;
}

