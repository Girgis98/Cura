import * as React from "react";

import { cn } from "@/lib/utils";

const Input = React.forwardRef<HTMLInputElement, React.ComponentProps<"input">>(
  ({ className, type, ...props }, ref) => {
    return (
      <input
        type={type}
        className={cn(
          "flex h-10 w-full rounded-xl border border-line/20 bg-surface px-3 py-2 text-sm text-ink outline-none transition",
          "placeholder:text-ink-soft hover:border-teal/40 focus:border-teal focus:ring-2 focus:ring-teal/20",
          "disabled:cursor-not-allowed disabled:bg-mist/70 disabled:opacity-80",
          className
        )}
        ref={ref}
        {...props}
      />
    );
  }
);
Input.displayName = "Input";

export { Input };
