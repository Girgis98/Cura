import { ReviewQueue } from "@/components/review/review-queue";
import { AppShell } from "@/components/app-shell";
import { RoleGate } from "@/components/role-gate";

export default function ReviewPage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["admin", "moderator", "review_agent"]}>
        <ReviewQueue />
      </RoleGate>
    </AppShell>
  );
}
