import * as React from "react";

import { cn } from "@/lib/utils";

// components.md: border outline, rounded-md, 40 px tall; error adds a destructive outline.
function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "flex h-10 w-full min-w-0 rounded-md border border-border bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive file:mr-3 file:border-0 file:bg-transparent file:text-sm file:font-medium",
        type === "file" && "py-2",
        className,
      )}
      {...props}
    />
  );
}

export { Input };
