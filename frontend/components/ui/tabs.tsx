"use client";

import Link from "next/link";

import { cn } from "@/lib/utils";

export type TabItem = {
  id: string;
  label: string;
  href?: string;
};

export function Tabs({
  items,
  activeId,
  onChange,
  className,
  "aria-label": ariaLabel = "Sections"
}: {
  items: TabItem[];
  activeId: string;
  onChange?: (id: string) => void;
  className?: string;
  "aria-label"?: string;
}) {
  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cn("cura-panel flex flex-wrap gap-1 p-1.5", className)}
    >
      {items.map((item) => {
        const selected = item.id === activeId;
        const classes = cn(
          "rounded-xl px-3.5 py-2 text-sm font-medium transition",
          selected
            ? "bg-teal text-white shadow-soft"
            : "text-ink-muted hover:bg-teal-soft/70 hover:text-ink"
        );

        if (item.href) {
          return (
            <Link
              key={item.id}
              href={item.href}
              role="tab"
              aria-selected={selected}
              className={classes}
            >
              {item.label}
            </Link>
          );
        }

        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={selected}
            className={classes}
            onClick={() => onChange?.(item.id)}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}
