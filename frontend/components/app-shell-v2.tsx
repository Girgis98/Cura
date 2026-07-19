"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  BookOpen,
  ClipboardCheck,
  FilePlus2,
  FlaskConical,
  Home,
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

type NavItem = {
  href: string;
  label: string;
  shortLabel?: string;
  roles: UserRole[];
  icon: typeof MessageSquare;
  group: "patient" | "staff";
};

const navigation: NavItem[] = [
  { href: "/home", label: "Home", roles: ["patient"], icon: Home, group: "patient" },
  {
    href: "/chat",
    label: "Ask Cura",
    shortLabel: "Ask",
    roles: ["patient"],
    icon: MessageSquare,
    group: "patient"
  },
  {
    href: "/knowledge-bases",
    label: "Knowledge spaces",
    shortLabel: "Spaces",
    roles: ["patient"],
    icon: BookOpen,
    group: "patient"
  },
  {
    href: "/knowledge-base-requests",
    label: "Request a space",
    shortLabel: "Request",
    roles: ["patient"],
    icon: FilePlus2,
    group: "patient"
  },
  {
    href: "/admin",
    label: "Overview",
    roles: ["admin"],
    icon: LayoutDashboard,
    group: "staff"
  },
  {
    href: "/agent",
    label: "Escalations",
    roles: ["agent", "admin"],
    icon: Users,
    group: "staff"
  },
  {
    href: "/review",
    label: "Review queue",
    shortLabel: "Review",
    roles: ["admin", "moderator", "review_agent"],
    icon: ClipboardCheck,
    group: "staff"
  },
  {
    href: "/admin/knowledge-base",
    label: "Knowledge",
    roles: ["admin", "moderator"],
    icon: BookOpen,
    group: "staff"
  },
  {
    href: "/admin/users",
    label: "Users & roles",
    shortLabel: "Users",
    roles: ["admin"],
    icon: Users,
    group: "staff"
  },
  {
    href: "/admin/audit",
    label: "Audit logs",
    shortLabel: "Audit",
    roles: ["admin"],
    icon: ShieldCheck,
    group: "staff"
  },
  {
    href: "/admin/setup/providers",
    label: "AI setup",
    roles: ["admin"],
    icon: Settings2,
    group: "staff"
  },
  {
    href: "/admin/playground",
    label: "LLM playground",
    shortLabel: "Playground",
    roles: ["admin"],
    icon: FlaskConical,
    group: "staff"
  }
];

const patientKbPaths = ["/knowledge-bases", "/my-knowledge-bases", "/knowledge-base-requests"];

function isNavActive(href: string, pathname: string): boolean {
  if (href === "/knowledge-bases") {
    return (
      pathname === "/knowledge-bases" ||
      pathname.startsWith("/knowledge-bases/") ||
      pathname === "/my-knowledge-bases"
    );
  }
  if (href === "/knowledge-base-requests") {
    return pathname === href || pathname.startsWith(`${href}/`);
  }
  if (href === "/home") {
    return pathname === "/home";
  }
  if (href === "/admin") {
    return pathname === "/admin";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

function crumbForPath(pathname: string, role: UserRole | undefined): string {
  if (pathname.startsWith("/home")) return "Home";
  if (pathname.startsWith("/chat")) return "Ask Cura";
  if (patientKbPaths.some((path) => pathname === path || pathname.startsWith(`${path}/`))) {
    if (pathname.startsWith("/knowledge-base-requests")) return "Request a space";
    if (pathname.startsWith("/my-knowledge-bases")) return "Knowledge spaces";
    return "Knowledge spaces";
  }
  if (pathname.startsWith("/agent")) return "Escalations";
  if (pathname.startsWith("/review")) return "Review queue";
  if (pathname.startsWith("/admin/setup/providers")) return "AI setup";
  if (pathname.startsWith("/admin/playground")) return "LLM playground";
  if (pathname.startsWith("/admin/users")) return "Users and roles";
  if (pathname.startsWith("/admin/audit")) return "Audit history";
  if (pathname.startsWith("/admin/knowledge-base")) return "Knowledge";
  if (pathname.startsWith("/admin")) return "Overview";
  return role === "patient" ? "Care space" : "Operations";
}

function SideNavLinks({
  items,
  activeHref,
  onNavigate,
  label
}: {
  items: NavItem[];
  activeHref: string | undefined;
  onNavigate?: () => void;
  label: string;
}) {
  return (
    <nav aria-label={label} className="grid gap-1.5">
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
              "flex items-center gap-2.5 rounded-[10px] px-3 py-2.5 text-sm font-medium transition",
              isCurrent
                ? "bg-white text-nav shadow-soft"
                : "text-nav-muted hover:bg-white/10 hover:text-white"
            )}
          >
            <span
              className={cn(
                "grid h-[22px] w-[22px] place-items-center rounded-[7px] text-xs",
                isCurrent ? "bg-teal-soft text-teal" : "bg-white/10"
              )}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span>{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}

export function AppShellV2({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { session, signOut } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const visibleNavigation = useMemo(
    () =>
      session ? navigation.filter((item) => item.roles.includes(session.user.role)) : [],
    [session]
  );
  const patientItems = visibleNavigation.filter((item) => item.group === "patient");
  const staffItems = visibleNavigation.filter((item) => item.group === "staff");
  const activeNavigationHref = visibleNavigation
    .filter((item) => isNavActive(item.href, pathname))
    .sort((left, right) => right.href.length - left.href.length)[0]?.href;

  const isPatient = session?.user.role === "patient";
  const crumb = crumbForPath(pathname, session?.user.role);
  const sectionLabel = isPatient ? "Your care space" : "Care operations";

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  function logout() {
    signOut();
    router.push("/");
  }

  const accountCard = session ? (
    <div className="flex items-center gap-2.5 border-t border-white/15 px-1 pt-3">
      <span className="grid h-8 w-8 place-items-center rounded-full bg-teal-soft text-sm font-bold text-teal">
        {session.user.display_name.slice(0, 1).toUpperCase()}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] font-semibold text-white">{session.user.display_name}</p>
        <p className="truncate text-[11px] capitalize text-nav-muted">
          {session.user.role.replaceAll("_", " ")}
        </p>
      </div>
      <Button
        variant="ghost"
        size="small"
        className="text-nav-muted hover:bg-white/10 hover:text-white"
        onClick={logout}
      >
        Sign out
      </Button>
    </div>
  ) : (
    <Button asChild variant="secondary" size="small">
      <Link href="/login">Sign in</Link>
    </Button>
  );

  const sideContent = (
    <>
      <Link href={isPatient ? "/home" : "/admin"} className="flex items-center gap-2.5 px-2">
        <span className="grid h-9 w-9 place-items-center rounded-[11px] bg-teal-bright font-display text-lg text-white">
          C
        </span>
        <span className="font-display text-[23px] text-white">Cura</span>
      </Link>

      <div>
        <p className="mb-2 px-2.5 text-[11px] font-bold uppercase tracking-[0.12em] text-[#86aaa4]">
          {sectionLabel}
        </p>
        {patientItems.length > 0 ? (
          <SideNavLinks
            items={patientItems}
            activeHref={activeNavigationHref}
            onNavigate={() => setMobileOpen(false)}
            label="Patient navigation"
          />
        ) : null}
        {staffItems.length > 0 ? (
          <SideNavLinks
            items={staffItems}
            activeHref={activeNavigationHref}
            onNavigate={() => setMobileOpen(false)}
            label="Staff navigation"
          />
        ) : null}
      </div>

      <div className="mt-auto grid gap-3">{accountCard}</div>
    </>
  );

  return (
    <div className="min-h-screen bg-mist text-ink">
      <div className="md:grid md:min-h-screen md:grid-cols-[248px_minmax(0,1fr)]">
        <aside className="hidden flex-col gap-5 bg-nav px-4 py-5 text-white md:flex">{sideContent}</aside>

        <div className="min-w-0">
          <header className="sticky top-0 z-30 flex h-[72px] items-center justify-between gap-4 border-b border-line bg-surface/90 px-4 backdrop-blur sm:px-8">
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="ghost"
                size="small"
                className="md:hidden"
                aria-expanded={mobileOpen}
                aria-controls="shell-v2-mobile-nav"
                onClick={() => setMobileOpen((open) => !open)}
              >
                {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
                <span className="sr-only">{mobileOpen ? "Close menu" : "Open menu"}</span>
              </Button>
              <p className="text-[13px] text-ink-muted">
                {isPatient ? "Patient" : "Staff"} · <strong className="text-ink">{crumb}</strong>
              </p>
            </div>
            <div className="flex items-center gap-2">
              <ThemeToggle />
            </div>
          </header>

          {mobileOpen ? (
            <div
              className="fixed inset-0 z-40 bg-black/40 md:hidden"
              aria-hidden="true"
              onClick={() => setMobileOpen(false)}
            />
          ) : null}

          <div
            id="shell-v2-mobile-nav"
            className={cn(
              "fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col gap-5 bg-nav px-4 py-5 text-white transition-transform md:hidden",
              mobileOpen ? "translate-x-0" : "-translate-x-full"
            )}
          >
            {sideContent}
          </div>

          <main className="mx-auto max-w-[1420px] px-4 py-7 sm:px-8 sm:py-10">{children}</main>

          {isPatient ? (
            <nav
              aria-label="Mobile patient navigation"
              className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-4 gap-1 border-t border-line bg-surface/95 px-2 py-2 backdrop-blur md:hidden"
            >
              {patientItems.map((item) => {
                const Icon = item.icon;
                const current = activeNavigationHref === item.href;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={cn(
                      "flex flex-col items-center gap-1 rounded-lg px-1 py-2 text-[11px] font-medium",
                      current ? "bg-teal-soft text-teal" : "text-ink-muted"
                    )}
                  >
                    <Icon className="h-4 w-4" aria-hidden="true" />
                    {item.shortLabel ?? item.label}
                  </Link>
                );
              })}
            </nav>
          ) : null}
        </div>
      </div>
    </div>
  );
}
