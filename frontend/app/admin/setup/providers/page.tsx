import { AppShell } from "@/components/app-shell";
import { ProviderSetupWorkspace } from "@/components/admin/provider-setup-workspace";
import { RoleGate } from "@/components/role-gate";

export default function ProviderSetupPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin"]}>
        <ProviderSetupWorkspace />
      </RoleGate>
    </AppShell>
  );
}
