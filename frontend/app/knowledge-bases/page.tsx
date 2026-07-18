import { AppShell } from "@/components/app-shell";
import { KnowledgeBasePortal } from "@/components/knowledge-bases/knowledge-base-portal";
import { RoleGate } from "@/components/role-gate";

export default function KnowledgeBasesPage() {
  return <AppShell><RoleGate allowedRoles={["patient"]}><KnowledgeBasePortal mode="available" /></RoleGate></AppShell>;
}
