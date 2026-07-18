"use client";

import { AppShellV1 } from "@/components/app-shell-v1";
import { AppShellV2 } from "@/components/app-shell-v2";
import { isShellV2Enabled } from "@/lib/ui-flags";

export function AppShell({ children }: { children: React.ReactNode }) {
  if (isShellV2Enabled()) {
    return <AppShellV2>{children}</AppShellV2>;
  }
  return <AppShellV1>{children}</AppShellV1>;
}
