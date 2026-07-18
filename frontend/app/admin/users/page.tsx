import { AppShell } from "@/components/app-shell";
import { UserManagementWorkspace } from "@/components/admin/user-management-workspace";
import { RoleGate } from "@/components/role-gate";

export default function AdminUsersPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin"]}>
        <UserManagementWorkspace />
      </RoleGate>
    </AppShell>
  );
}
