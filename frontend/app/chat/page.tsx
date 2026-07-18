import { AppShell } from "@/components/app-shell";
import { ChatWorkspace } from "@/components/chat/chat-workspace";
import { RoleGate } from "@/components/role-gate";

export default function ChatPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["patient"]}>
        <ChatWorkspace />
      </RoleGate>
    </AppShell>
  );
}
