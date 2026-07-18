"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { login } from "@/lib/api";
import type { UserRole } from "@/lib/contracts/auth";
import { isShellV2Enabled } from "@/lib/ui-flags";

const destinationByRole: Record<UserRole, string> = {
  patient: "/chat",
  agent: "/agent",
  moderator: "/admin/knowledge-base",
  review_agent: "/review",
  admin: "/admin"
};

function destinationForRole(role: UserRole): string {
  if (role === "patient" && isShellV2Enabled()) {
    return "/home";
  }
  return destinationByRole[role];
}

export function LoginForm() {
  const router = useRouter();
  const { signIn } = useAuth();
  const [email, setEmail] = useState("patient@cura.example.com");
  const [password, setPassword] = useState("demo-password-2026");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const result = await login(email, password);
      signIn(result.access_token, result.user, result.expires_in);
      router.replace(destinationForRole(result.user.role));
    } catch {
      setError("Unable to sign in with those credentials.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card className="w-full">
      <CardHeader>
        <p className="font-display text-3xl font-semibold tracking-tight text-ink">Cura</p>
        <h1 className="text-lg font-semibold text-ink">Sign in to the synthetic demo</h1>
        <p className="text-sm text-ink-muted">
          Demo credentials are pre-filled. Your signed-in session stays in this browser tab until
          it expires or you sign out.
        </p>
      </CardHeader>
      <CardContent>
        <form className="space-y-4" onSubmit={onSubmit}>
          <label className="block space-y-1.5 text-sm font-medium text-ink">
            Email
            <Input
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label className="block space-y-1.5 text-sm font-medium text-ink">
            Password
            <Input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>
          {error ? (
            <p role="alert" className="cura-alert-danger p-3 text-sm">
              {error}
            </p>
          ) : null}
          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
