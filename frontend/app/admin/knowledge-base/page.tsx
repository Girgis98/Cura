import { KnowledgeBaseWorkspace } from "@/components/admin/knowledge-base-workspace";
import { AppShell } from "@/components/app-shell";
import { RoleGate } from "@/components/role-gate";

export default function KnowledgeBasePage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin", "moderator"]}>
        <KnowledgeBaseWorkspace />
      </RoleGate>
    </AppShell>
  );
}
