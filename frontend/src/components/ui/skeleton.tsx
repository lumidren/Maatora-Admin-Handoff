import * as React from "react";

import { cn } from "@/lib/utils";

// components.md: muted blocks shaped like the content; hidden from screen readers.
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      aria-hidden="true"
      className={cn("rounded-sm bg-muted", className)}
      {...props}
    />
  );
}

export { Skeleton };
