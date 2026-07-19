import { LlmPlaygroundWorkspace } from "@/components/admin/llm-playground-workspace";
import { AppShell } from "@/components/app-shell";
import { RoleGate } from "@/components/role-gate";

export default function AdminLlmPlaygroundPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin"]}>
        <LlmPlaygroundWorkspace />
      </RoleGate>
    </AppShell>
  );
}
