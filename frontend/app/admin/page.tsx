import Link from "next/link";
import { BookOpen, ClipboardCheck, FlaskConical, Settings2, ShieldCheck, Users } from "lucide-react";

import { AdminRuntimeBanner } from "@/components/admin/admin-runtime-banner";
import { AppShell } from "@/components/app-shell";
import { RoleGate } from "@/components/role-gate";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";

export default function AdminPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin"]}>
        <div className="space-y-6">
          <section>
            <p className="cura-eyebrow">Administration</p>
            <h1 className="cura-title mt-2">Foundation administration is ready</h1>
            <p className="cura-lede mt-3">
              Manage private source documents, configure provider connections, validate model
              capabilities, and activate immutable runtime configurations.
            </p>
          </section>
          <AdminRuntimeBanner />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            <Card>
              <CardHeader>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-soft text-teal">
                  <BookOpen className="h-5 w-5" aria-hidden="true" />
                </span>
                <h2 className="pt-3 font-display text-xl font-semibold text-ink">Knowledge base</h2>
              </CardHeader>
              <CardContent className="space-y-4 text-sm leading-6 text-ink-muted">
                <p>Upload, prepare, and publish private source documents for grounded answers.</p>
                <Button asChild variant="secondary">
                  <Link href="/admin/knowledge-base">Open knowledge base</Link>
                </Button>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-soft text-teal">
                  <ClipboardCheck className="h-5 w-5" aria-hidden="true" />
                </span>
                <h2 className="pt-3 font-display text-xl font-semibold text-ink">Review queue</h2>
              </CardHeader>
              <CardContent className="space-y-4 text-sm leading-6 text-ink-muted">
                <p>
                  Inspect submitted personal spaces, record review decisions, and retry failed
                  approved processing.
                </p>
                <Button asChild variant="secondary">
                  <Link href="/review">Open review queue</Link>
                </Button>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-soft text-teal">
                  <Users className="h-5 w-5" aria-hidden="true" />
                </span>
                <h2 className="pt-3 font-display text-xl font-semibold text-ink">Users and roles</h2>
              </CardHeader>
              <CardContent className="space-y-4 text-sm leading-6 text-ink-muted">
                <p>
                  Assign fixed roles, disable access safely, and apply changes on each user&apos;s
                  next request.
                </p>
                <Button asChild variant="secondary">
                  <Link href="/admin/users">Manage users</Link>
                </Button>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-soft text-teal">
                  <ShieldCheck className="h-5 w-5" aria-hidden="true" />
                </span>
                <h2 className="pt-3 font-display text-xl font-semibold text-ink">Audit history</h2>
              </CardHeader>
              <CardContent className="space-y-4 text-sm leading-6 text-ink-muted">
                <p>
                  Search redacted operational history for access, review, provider, and ingestion
                  investigations.
                </p>
                <Button asChild variant="secondary">
                  <Link href="/admin/audit">Open audit history</Link>
                </Button>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-soft text-teal">
                  <Settings2 className="h-5 w-5" aria-hidden="true" />
                </span>
                <h2 className="pt-3 font-display text-xl font-semibold text-ink">Providers</h2>
              </CardHeader>
              <CardContent className="space-y-4 text-sm leading-6 text-ink-muted">
                <p>Connect providers, assign model roles, and activate runtime configuration.</p>
                <Button asChild variant="secondary">
                  <Link href="/admin/setup/providers">Open provider setup</Link>
                </Button>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-soft text-teal">
                  <FlaskConical className="h-5 w-5" aria-hidden="true" />
                </span>
                <h2 className="pt-3 font-display text-xl font-semibold text-ink">LLM playground</h2>
              </CardHeader>
              <CardContent className="space-y-4 text-sm leading-6 text-ink-muted">
                <p>
                  Test the raw chat model with editable system prompts and shared conversation
                  memory.
                </p>
                <Button asChild variant="secondary">
                  <Link href="/admin/playground">Open LLM playground</Link>
                </Button>
              </CardContent>
            </Card>
          </div>
        </div>
      </RoleGate>
    </AppShell>
  );
}
