import * as React from "react";

import { cn } from "@/lib/utils";

const Textarea = React.forwardRef<HTMLTextAreaElement, React.ComponentProps<"textarea">>(
  ({ className, ...props }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        "flex min-h-24 w-full resize-y rounded-xl border border-line/20 bg-surface px-3 py-2.5 text-sm text-ink outline-none transition",
        "placeholder:text-ink-soft hover:border-teal/40 focus:border-teal focus:ring-2 focus:ring-teal/20",
        "disabled:cursor-not-allowed disabled:bg-mist/70 disabled:opacity-80",
        className
      )}
      {...props}
    />
  )
);
Textarea.displayName = "Textarea";

export { Textarea };
