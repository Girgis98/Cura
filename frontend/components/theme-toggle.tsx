"use client";

import { Monitor, Moon, Sun } from "lucide-react";

import { useTheme } from "@/components/theme-provider";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const labels = {
  light: "Light",
  dark: "Dark",
  system: "System"
} as const;

export function ThemeToggle({ className }: { className?: string }) {
  const { preference, cyclePreference } = useTheme();
  const Icon = preference === "dark" ? Moon : preference === "light" ? Sun : Monitor;

  return (
    <Button
      type="button"
      variant="secondary"
      size="small"
      className={cn("gap-1.5", className)}
      onClick={cyclePreference}
      aria-label={`Theme: ${labels[preference]}. Click to change.`}
      title={`Theme: ${labels[preference]}`}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      <span className="hidden sm:inline">{labels[preference]}</span>
    </Button>
  );
}
