"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { apiRequest, isApiError } from "@/lib/api";
import type { RuntimeConfigurationResponse } from "@/lib/types";

export function AdminRuntimeBanner() {
  const { session } = useAuth();
  const [needsSetup, setNeedsSetup] = useState(false);
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    const accessToken = session?.accessToken;
    if (!accessToken) {
      return;
    }
    let active = true;
    void apiRequest<RuntimeConfigurationResponse>("/runtime-configurations/current", {
      accessToken
    })
      .then((response) => {
        if (active) {
          setNeedsSetup(response.configuration === null);
          setChecked(true);
        }
      })
      .catch((error: unknown) => {
        if (!active) {
          return;
        }
        // Keep the home page usable if the status check fails; provider setup
        // remains reachable from the cards below.
        if (!(isApiError(error) && error.status === 401)) {
          setNeedsSetup(false);
          setChecked(true);
        }
      });
    return () => {
      active = false;
    };
  }, [session?.accessToken]);

  if (!checked || !needsSetup) {
    return null;
  }

  return (
    <div className="cura-alert-warning rounded-2xl border px-4 py-4 text-sm leading-6" role="status">
      <p className="font-semibold text-ink">Provider setup required</p>
      <p className="mt-1 text-ink-muted">
        There is no active runtime configuration. Patient chat cannot answer knowledge questions
        until you connect a provider, assign generation and embedding profiles, and activate a
        runtime.
      </p>
      <div className="mt-3">
        <Button asChild size="small">
          <Link href="/admin/setup/providers">Open provider setup</Link>
        </Button>
      </div>
    </div>
  );
}
