"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Activity, ShieldCheck } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import type { UserRole } from "@/lib/types";
import { cn } from "@/lib/utils";

const navigation: Array<{ href: string; label: string; roles: UserRole[] }> = [
  { href: "/chat", label: "Patient chat", roles: ["patient"] },
  { href: "/agent", label: "Agent console", roles: ["agent", "admin"] },
  { href: "/admin", label: "Administration", roles: ["admin"] },
  { href: "/admin/knowledge-base", label: "Knowledge base", roles: ["admin"] },
  { href: "/admin/setup/providers", label: "Provider setup", roles: ["admin"] }
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { session, signOut } = useAuth();
  const visibleNavigation = session
    ? navigation.filter((item) => item.roles.includes(session.user.role))
    : [];
  const activeNavigationHref = visibleNavigation
    .filter((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))
    .sort((left, right) => right.href.length - left.href.length)[0]?.href;

  function logout() {
    signOut();
    router.push("/");
  }

  return (
    <div className="min-h-screen bg-mist text-ink">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-4">
          <Link href="/" className="flex items-center gap-2 font-bold tracking-tight">
            <Activity className="h-5 w-5 text-teal" aria-hidden="true" />
            Cura
          </Link>
          <div className="flex items-center gap-3 text-xs text-slate-600">
            <ShieldCheck className="h-4 w-4 text-teal" aria-hidden="true" />
            Synthetic-data foundation
          </div>
        </div>
      </header>
      <div className="mx-auto grid max-w-6xl gap-6 px-6 py-8 md:grid-cols-[13rem_1fr]">
        <aside className="rounded-xl border border-slate-200 bg-white p-3">
          <nav aria-label="Primary navigation" className="space-y-1">
            {visibleNavigation.map((item) => {
              const isCurrent = activeNavigationHref === item.href;

              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={isCurrent ? "page" : undefined}
                  className={cn(
                    "block rounded-md px-3 py-2 text-sm font-medium",
                    isCurrent
                      ? "bg-teal text-white"
                      : "text-slate-700 hover:bg-mist hover:text-ink"
                  )}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <div className="mt-6 border-t border-slate-100 pt-4">
            {session ? (
              <>
                <p className="px-3 text-xs font-medium text-ink">{session.user.display_name}</p>
                <p className="px-3 pt-1 text-xs capitalize text-slate-500">{session.user.role}</p>
                <Button variant="ghost" size="small" className="mt-2" onClick={logout}>
                  Sign out
                </Button>
              </>
            ) : (
              <Button asChild variant="secondary" size="small">
                <Link href="/login">Sign in</Link>
              </Button>
            )}
          </div>
        </aside>
        <main>{children}</main>
      </div>
    </div>
  );
}
