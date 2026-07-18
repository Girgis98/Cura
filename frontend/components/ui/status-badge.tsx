import { cn } from "@/lib/utils";

type StatusTone = "neutral" | "positive" | "warning" | "danger" | "info";

const toneClasses: Record<StatusTone, string> = {
  neutral: "border-line bg-surface text-ink-muted",
  positive: "border-teal/25 bg-teal-soft text-teal-deep dark:text-teal-bright",
  warning: "cura-alert-warning border",
  danger: "cura-alert-danger border",
  info: "border-teal/20 bg-surface text-teal"
};

const dotClasses: Record<StatusTone, string> = {
  neutral: "bg-ink-soft",
  positive: "bg-teal shadow-[0_0_0_3px_rgba(8,127,115,0.12)]",
  warning: "bg-[rgb(var(--warning-fg))]",
  danger: "bg-[rgb(var(--danger-fg))]",
  info: "bg-teal"
};

export function StatusBadge({
  children,
  tone = "neutral",
  className,
  showDot = true
}: {
  children: React.ReactNode;
  tone?: StatusTone;
  className?: string;
  showDot?: boolean;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[0.7rem] font-semibold tracking-wide",
        toneClasses[tone],
        className
      )}
    >
      {showDot ? (
        <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", dotClasses[tone])} aria-hidden="true" />
      ) : null}
      {children}
    </span>
  );
}
