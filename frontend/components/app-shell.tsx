"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BookOpen,
  ClipboardCheck,
  LayoutDashboard,
  Menu,
  MessageSquare,
  Settings2,
  ShieldCheck,
  Users,
  X
} from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import type { UserRole } from "@/lib/types";
import { cn } from "@/lib/utils";

const patientKbPaths = ["/knowledge-bases", "/my-knowledge-bases", "/knowledge-base-requests"];

const navigation: Array<{
  href: string;
  label: string;
  roles: UserRole[];
  icon: typeof MessageSquare;
}> = [
  { href: "/chat", label: "Chat", roles: ["patient"], icon: MessageSquare },
  { href: "/agent", label: "Agent", roles: ["agent", "admin"], icon: Users },
  { href: "/admin", label: "Admin", roles: ["admin"], icon: LayoutDashboard },
  { href: "/knowledge-bases", label: "Knowledge bases", roles: ["patient"], icon: BookOpen },
  {
    href: "/admin/knowledge-base",
    label: "Knowledge base",
    roles: ["admin", "moderator"],
    icon: BookOpen
  },
  {
    href: "/review",
    label: "Review",
    roles: ["admin", "moderator", "review_agent"],
    icon: ClipboardCheck
  },
  { href: "/admin/setup/providers", label: "Providers", roles: ["admin"], icon: Settings2 }
];

function isNavActive(href: string, pathname: string): boolean {
  if (href === "/knowledge-bases") {
    return patientKbPaths.some((path) => pathname === path || pathname.startsWith(`${path}/`));
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

function NavigationLinks({
  items,
  activeHref,
  onNavigate
}: {
  items: typeof navigation;
  activeHref: string | undefined;
  onNavigate?: () => void;
}) {
  return (
    <nav aria-label="Primary navigation" className="space-y-1">
      {items.map((item) => {
        const isCurrent = activeHref === item.href;
        const Icon = item.icon;

        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={isCurrent ? "page" : undefined}
            onClick={onNavigate}
            className={cn(
              "flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium",
              isCurrent
                ? "bg-teal text-white"
                : "text-slate-700 hover:bg-mist hover:text-ink"
            )}
          >
            <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { session, signOut } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const visibleNavigation = session
    ? navigation.filter((item) => item.roles.includes(session.user.role))
    : [];
  const activeNavigationHref = visibleNavigation
    .filter((item) => isNavActive(item.href, pathname))
    .sort((left, right) => right.href.length - left.href.length)[0]?.href;

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  function logout() {
    signOut();
    router.push("/");
  }

  const accountBlock = (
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
  );

  return (
    <div className="min-h-screen bg-mist text-ink">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="small"
              className="md:hidden"
              aria-expanded={mobileOpen}
              aria-controls="mobile-nav"
              onClick={() => setMobileOpen((open) => !open)}
            >
              {mobileOpen ? (
                <X className="h-5 w-5" aria-hidden="true" />
              ) : (
                <Menu className="h-5 w-5" aria-hidden="true" />
              )}
              <span className="sr-only">{mobileOpen ? "Close menu" : "Open menu"}</span>
            </Button>
            <Link href="/" className="flex items-center gap-2 font-bold tracking-tight">
              <Activity className="h-5 w-5 text-teal" aria-hidden="true" />
              Cura
            </Link>
          </div>
          <div className="flex items-center gap-3 text-xs text-slate-600">
            <ShieldCheck className="h-4 w-4 text-teal" aria-hidden="true" />
            <span className="hidden sm:inline">Synthetic-data foundation</span>
          </div>
        </div>
      </header>

      {mobileOpen ? (
        <div
          className="fixed inset-0 z-40 bg-ink/30 md:hidden"
          aria-hidden="true"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}

      <div
        id="mobile-nav"
        className={cn(
          "fixed inset-y-0 left-0 z-50 w-72 max-w-[85vw] border-r border-slate-200 bg-white p-4 shadow-lg transition-transform md:hidden",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <p className="mb-3 px-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
          Menu
        </p>
        <NavigationLinks
          items={visibleNavigation}
          activeHref={activeNavigationHref}
          onNavigate={() => setMobileOpen(false)}
        />
        {accountBlock}
      </div>

      <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 sm:px-6 md:grid-cols-[14rem_1fr] md:py-8">
        <aside className="hidden rounded-xl border border-slate-200 bg-white p-3 md:block">
          <NavigationLinks items={visibleNavigation} activeHref={activeNavigationHref} />
          {accountBlock}
        </aside>
        <main className="min-w-0">{children}</main>
      </div>
    </div>
  );
}
