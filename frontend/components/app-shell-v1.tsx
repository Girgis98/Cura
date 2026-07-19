"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BookOpen,
  ClipboardCheck,
  FilePlus2,
  FlaskConical,
  LayoutDashboard,
  Menu,
  MessageSquare,
  Settings2,
  ShieldCheck,
  Users,
  X
} from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import type { UserRole } from "@/lib/contracts/auth";
import { cn } from "@/lib/utils";

const patientKbPaths = ["/knowledge-bases", "/my-knowledge-bases", "/knowledge-base-requests"];

const navigation: Array<{
  href: string;
  label: string;
  roles: UserRole[];
  icon: typeof MessageSquare;
}> = [
  { href: "/chat", label: "Chat", roles: ["patient"], icon: MessageSquare },
  {
    href: "/knowledge-base-requests",
    label: "Request a space",
    roles: ["patient"],
    icon: FilePlus2
  },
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
  { href: "/admin/users", label: "Users & roles", roles: ["admin"], icon: Users },
  { href: "/admin/audit", label: "Audit logs", roles: ["admin"], icon: ShieldCheck },
  { href: "/admin/setup/providers", label: "Providers", roles: ["admin"], icon: Settings2 },
  { href: "/admin/playground", label: "LLM playground", roles: ["admin"], icon: FlaskConical }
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
              "group flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium transition",
              isCurrent
                ? "bg-teal text-white shadow-soft"
                : "text-ink-muted hover:bg-teal-soft/70 hover:text-ink"
            )}
          >
            <span
              className={cn(
                "flex h-7 w-7 items-center justify-center rounded-lg transition",
                isCurrent ? "bg-surface/15" : "bg-mist-deep/70 group-hover:bg-surface/90"
              )}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            </span>
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function AppShellV1({ children }: { children: React.ReactNode }) {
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
    <div className="mt-auto border-t border-line/15 pt-4">
      {session ? (
        <div className="rounded-xl bg-mist/80 px-3 py-3">
          <p className="text-sm font-semibold text-ink">{session.user.display_name}</p>
          <p className="pt-0.5 text-xs capitalize tracking-wide text-ink-muted">
            {session.user.role.replaceAll("_", " ")}
          </p>
          <Button variant="ghost" size="small" className="mt-2 -ml-1" onClick={logout}>
            Sign out
          </Button>
        </div>
      ) : (
        <Button asChild variant="secondary" size="small">
          <Link href="/login">Sign in</Link>
        </Button>
      )}
    </div>
  );

  return (
    <div className="min-h-screen text-ink">
      <header className="sticky top-0 z-30 border-b border-line/15 bg-surface/75 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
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
            <Link href="/" className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal text-white shadow-soft">
                <Activity className="h-4 w-4" aria-hidden="true" />
              </span>
              <span className="font-display text-xl font-semibold tracking-tight">Cura</span>
            </Link>
          </div>
          <div className="flex items-center gap-2">
            <div className="hidden items-center gap-2 rounded-full border border-line/15 bg-surface/70 px-3 py-1.5 text-xs text-ink-muted sm:flex">
              <ShieldCheck className="h-3.5 w-3.5 text-teal" aria-hidden="true" />
              <span>Synthetic-data foundation</span>
            </div>
            <ThemeToggle />
          </div>
        </div>
      </header>

      {mobileOpen ? (
        <div
          className="fixed inset-0 z-40 bg-ink/35 backdrop-blur-sm md:hidden dark:bg-black/50"
          aria-hidden="true"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}

      <div
        id="mobile-nav"
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col border-r border-line/15 bg-surface/95 p-4 shadow-panel backdrop-blur-xl transition-transform md:hidden",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <p className="cura-eyebrow mb-3 px-1">Menu</p>
        <NavigationLinks
          items={visibleNavigation}
          activeHref={activeNavigationHref}
          onNavigate={() => setMobileOpen(false)}
        />
        <div className="mt-6 flex flex-1 flex-col">{accountBlock}</div>
      </div>

      <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 sm:px-6 md:grid-cols-[15rem_1fr] md:py-8">
        <aside className="cura-panel hidden p-3 md:flex md:min-h-[calc(100vh-7.5rem)] md:flex-col">
          <p className="cura-eyebrow mb-3 px-2">Workspace</p>
          <NavigationLinks items={visibleNavigation} activeHref={activeNavigationHref} />
          <div className="mt-6 flex flex-1 flex-col">{accountBlock}</div>
        </aside>
        <main className="min-w-0">{children}</main>
      </div>
    </div>
  );
}
