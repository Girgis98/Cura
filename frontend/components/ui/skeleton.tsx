import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn("animate-pulse rounded-lg bg-mist-deep/80 dark:bg-mist-deep", className)}
      aria-hidden="true"
    />
  );
}
