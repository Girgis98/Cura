import { AppShell } from "@/components/app-shell";
import { KnowledgeBasePortal } from "@/components/knowledge-bases/knowledge-base-portal";
import { RoleGate } from "@/components/role-gate";

export default function MyKnowledgeBasesPage() {
  return <AppShell><RoleGate allowedRoles={["patient"]}><KnowledgeBasePortal mode="mine" /></RoleGate></AppShell>;
}
