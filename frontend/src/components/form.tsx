// Small form helpers: a labelled field with its message underneath (components.md Input and
// Label), and one place that turns an API error into field messages or a toast.
import * as React from "react";
import type { FieldValues, Path, UseFormSetError } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { Label } from "@/components/ui/label";

import { FieldMessage } from "./parts";

export function Field({
  id,
  label,
  required,
  error,
  hint,
  children,
}: {
  id: string;
  label: string;
  required?: boolean;
  error?: string;
  hint?: string;
  children: React.ReactElement<{
    id?: string;
    "aria-invalid"?: boolean;
    "aria-describedby"?: string;
  }>;
}) {
  const msgId = `${id}-message`;
  const control = React.cloneElement(children, {
    id,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": error ? msgId : hint ? `${id}-hint` : undefined,
  });
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id} required={required}>
        {label}
      </Label>
      {control}
      {hint && !error ? (
        <p id={`${id}-hint`} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null}
      <FieldMessage id={msgId} message={error} />
    </div>
  );
}

/**
 * Shows an API error where it belongs: 422 details and 409s tied to a field go under that field;
 * anything else is a toast that stays until closed (components.md Toast).
 */
export function showApiError<T extends FieldValues>(
  err: unknown,
  setError?: UseFormSetError<T>,
  fieldFor409?: Partial<Record<string, Path<T>>>,
): void {
  if (err instanceof ApiError) {
    if (setError) {
      const fields = err.fieldErrors();
      const named = fieldFor409?.[err.code];
      if (named) {
        setError(named, { message: err.message });
        return;
      }
      const keys = Object.keys(fields);
      if ((err.status === 422 || err.status === 409) && keys.length > 0) {
        for (const k of keys) setError(k as Path<T>, { message: fields[k] });
        return;
      }
    }
    toast.error(err.message, { duration: Infinity });
    return;
  }
  toast.error("Couldn't reach the server. Check the connection and try again.", {
    duration: Infinity,
  });
}
