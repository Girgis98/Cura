import { AppShell } from "@/components/app-shell";
import { AuditWorkspace } from "@/components/admin/audit-workspace";
import { RoleGate } from "@/components/role-gate";

export default function AdminAuditPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin"]}>
        <AuditWorkspace />
      </RoleGate>
    </AppShell>
  );
}
