import { AppShell } from "@/components/app-shell";
import { KnowledgeBasePortal } from "@/components/knowledge-bases/knowledge-base-portal";
import { RoleGate } from "@/components/role-gate";

export default function KnowledgeBaseRequestsPage() {
  return <AppShell><RoleGate allowedRoles={["patient"]}><KnowledgeBasePortal mode="requests" /></RoleGate></AppShell>;
}
