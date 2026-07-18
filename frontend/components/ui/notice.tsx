import { cn } from "@/lib/utils";

type NoticeTone = "info" | "warning" | "danger" | "success";

const toneClass: Record<NoticeTone, string> = {
  info: "cura-alert-info",
  warning: "cura-alert-warning",
  danger: "cura-alert-danger",
  success: "cura-alert-success"
};

export function Notice({
  tone = "info",
  title,
  children,
  className,
  role = "status"
}: {
  tone?: NoticeTone;
  title?: string;
  children: React.ReactNode;
  className?: string;
  role?: "status" | "alert";
}) {
  return (
    <div role={role} className={cn(toneClass[tone], "p-4 text-sm leading-6", className)}>
      {title ? <p className="font-semibold">{title}</p> : null}
      <div className={title ? "mt-1" : undefined}>{children}</div>
    </div>
  );
}
