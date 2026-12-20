import * as React from "react";

import { cn } from "@/lib/utils";

// components.md: flat, muted background or a divider outline, rounded-lg, no shadow.
function Card({
  className,
  tone = "outline",
  ...props
}: React.ComponentProps<"section"> & { tone?: "outline" | "muted" }) {
  return (
    <section
      data-slot="card"
      className={cn(
        "flex flex-col gap-4 rounded-lg p-6",
        tone === "muted" ? "bg-muted" : "border border-divider bg-background",
        className,
      )}
      {...props}
    />
  );
}

function CardHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="card-header"
      className={cn("flex items-center justify-between gap-4", className)}
      {...props}
    />
  );
}

function CardTitle({ className, ...props }: React.ComponentProps<"h2">) {
  return <h2 data-slot="card-title" className={cn("text-lg font-bold", className)} {...props} />;
}

function CardContent({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div data-slot="card-content" className={cn("flex flex-col gap-4", className)} {...props} />
  );
}

export { Card, CardContent, CardHeader, CardTitle };
