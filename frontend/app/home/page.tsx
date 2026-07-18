import { AppShell } from "@/components/app-shell";
import { PatientHome } from "@/components/patient/patient-home";
import { RoleGate } from "@/components/role-gate";

export default function PatientHomePage() {
  return (
    <AppShell>
      <RoleGate allowedRoles={["patient"]}>
        <PatientHome />
      </RoleGate>
    </AppShell>
  );
}
