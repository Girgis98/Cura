import { cn } from "@/lib/utils";

type StatusTone = "neutral" | "positive" | "warning" | "danger" | "info";

const toneClasses: Record<StatusTone, string> = {
  neutral: "border-line/20 bg-surface text-ink-muted",
  positive: "border-teal/25 bg-teal-soft text-teal-deep dark:text-teal-bright",
  warning: "cura-alert-warning border",
  danger: "cura-alert-danger border",
  info: "border-teal/20 bg-surface text-teal"
};

export function StatusBadge({
  children,
  tone = "neutral",
  className
}: {
  children: React.ReactNode;
  tone?: StatusTone;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-lg border px-2.5 py-1 text-[0.7rem] font-semibold tracking-wide",
        toneClasses[tone],
        className
      )}
    >
      {children}
    </span>
  );
}
