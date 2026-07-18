"use client";

import Link from "next/link";
import { Activity, ArrowRight, ShieldCheck } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { PatientHome } from "@/components/patient/patient-home";
import { AppShell } from "@/components/app-shell";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { isShellV2Enabled } from "@/lib/ui-flags";

function MarketingHome() {
  return (
    <main className="relative min-h-screen overflow-hidden px-6 py-16 text-ink sm:py-24">
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-[28rem] bg-[radial-gradient(ellipse_at_top,_rgba(8,127,115,0.18),_transparent_60%)] dark:bg-[radial-gradient(ellipse_at_top,_rgba(56,185,173,0.16),_transparent_60%)]"
        aria-hidden="true"
      />
      <div className="relative mx-auto flex max-w-3xl justify-end">
        <ThemeToggle />
      </div>
      <section className="relative mx-auto max-w-3xl">
        <div className="flex items-center gap-4">
          <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-teal text-white shadow-panel sm:h-16 sm:w-16">
            <Activity className="h-7 w-7 sm:h-8 sm:w-8" aria-hidden="true" />
          </span>
          <p className="font-display text-5xl font-semibold tracking-tight sm:text-6xl">Cura</p>
        </div>
        <h1 className="mt-8 max-w-2xl font-display text-2xl font-medium leading-snug tracking-tight text-ink sm:text-3xl">
          Grounded health information, with a clear path to a human when needed.
        </h1>
        <p className="mt-4 max-w-xl text-base leading-7 text-ink-muted sm:text-lg sm:leading-8">
          Answers come from an approved knowledge base with citations. Control hands off to a
          representative when that is safer.
        </p>
        <div className="mt-9">
          <Button asChild>
            <Link href="/login">
              Open synthetic demo
              <ArrowRight className="ml-2 h-4 w-4" aria-hidden="true" />
            </Link>
          </Button>
        </div>
        <aside className="cura-panel mt-16 flex gap-3 p-5 text-sm leading-6 text-ink-muted">
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-safety" aria-hidden="true" />
          <p>
            This assistant provides general health information from an available knowledge base. It
            does not provide a medical diagnosis and is not a substitute for a licensed healthcare
            professional. For urgent concerns, contact local emergency services or a qualified
            healthcare professional.
          </p>
        </aside>
      </section>
    </main>
  );
}

export default function HomePage() {
  const { session } = useAuth();

  if (isShellV2Enabled() && session?.user.role === "patient") {
    return (
      <AppShell>
        <PatientHome />
      </AppShell>
    );
  }

  return <MarketingHome />;
}
