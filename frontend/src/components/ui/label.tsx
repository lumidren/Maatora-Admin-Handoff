import { Label as LabelPrimitive } from "radix-ui";
import * as React from "react";

import { cn } from "@/lib/utils";

// components.md: text-sm font-medium above its field; "(required)" in words, not an asterisk.
function Label({
  className,
  required,
  children,
  ...props
}: React.ComponentProps<typeof LabelPrimitive.Root> & { required?: boolean }) {
  return (
    <LabelPrimitive.Root
      data-slot="label"
      className={cn("text-sm font-medium text-foreground", className)}
      {...props}
    >
      {children}
      {required ? <span className="font-normal text-muted-foreground"> (required)</span> : null}
    </LabelPrimitive.Root>
  );
}

export { Label };
