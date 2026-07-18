import Link from "next/link";

import { AppShell } from "@/components/app-shell";
import { RoleGate } from "@/components/role-gate";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";

export default function AdminPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin"]}>
        <Card>
          <CardHeader>
            <p className="text-sm font-semibold text-teal">Administration</p>
            <h1 className="text-2xl font-bold">Foundation administration is ready</h1>
          </CardHeader>
          <CardContent className="space-y-4 text-sm leading-6 text-slate-700">
            <p>
              Manage private source documents, configure provider connections, validate model
              capabilities, and activate immutable runtime configurations.
            </p>
            <div className="flex flex-wrap gap-3">
              <Button asChild variant="secondary">
                <Link href="/admin/knowledge-base">Open knowledge base</Link>
              </Button>
              <Button asChild variant="secondary">
                <Link href="/admin/setup/providers">Open provider setup</Link>
              </Button>
            </div>
          </CardContent>
        </Card>
      </RoleGate>
    </AppShell>
  );
}
