import { AppShell } from "@/components/app-shell";
import { KnowledgeBasePortal } from "@/components/knowledge-bases/knowledge-base-portal";
import { RoleGate } from "@/components/role-gate";

type PortalMode = "available" | "mine" | "requests";

function modeFromFilter(filter: string | string[] | undefined): PortalMode {
  const value = Array.isArray(filter) ? filter[0] : filter;
  if (value === "mine" || value === "requests" || value === "available") {
    return value;
  }
  return "available";
}

export default async function KnowledgeBasesPage({
  searchParams
}: {
  searchParams: Promise<{ filter?: string | string[] }>;
}) {
  const params = await searchParams;
  const mode = modeFromFilter(params.filter);

  return (
    <AppShell>
      <RoleGate allowedRoles={["patient"]}>
        <KnowledgeBasePortal mode={mode} />
      </RoleGate>
    </AppShell>
  );
}
