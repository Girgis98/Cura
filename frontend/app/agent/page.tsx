import { AppShell } from "@/components/app-shell";
import { AgentConsole } from "@/components/agent/agent-console";
import { RoleGate } from "@/components/role-gate";

export default function AgentPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["agent", "admin"]}>
        <AgentConsole />
      </RoleGate>
    </AppShell>
  );
}
