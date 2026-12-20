// components.md "Date and time picker" · P012 rule 6: a button that shows "10 Dec 2026" and opens
// a calendar in a popover; times are typed as 24-hour Cairo time. Values stay the strings the
// old native inputs gave ("YYYY-MM-DD" and "YYYY-MM-DDTHH:mm"), so schemas and the API mapping
// don't change. Field (form.tsx) clones id / aria-invalid / aria-describedby onto these.
import { CalendarIcon, XIcon } from "lucide-react";
import * as React from "react";
import { type Control, type FieldValues, type Path, useController } from "react-hook-form";

import { Calendar } from "@/components/ui/calendar";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cairoDateKey, formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

type AriaProps = {
  id?: string;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
};

export type DatePickerProps = AriaProps & {
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
  min?: string;
  max?: string;
  disabled?: boolean;
  /** Optional fields get a button that empties them. */
  clearable?: boolean;
  placeholder?: string;
  className?: string;
};

export function DatePicker({
  id,
  value,
  onChange,
  onBlur,
  min,
  max,
  disabled,
  clearable = false,
  placeholder = "Pick a date",
  className,
  "aria-invalid": invalid,
  "aria-describedby": describedBy,
}: DatePickerProps) {
  const [open, setOpen] = React.useState(false);
  const content = React.useRef<HTMLDivElement>(null);
  const valueId = React.useId();
  const shown = value ? formatDate(value) : "";
  return (
    <div className={cn("relative flex w-full", className)}>
      <Popover
        // Modal: it holds focus itself, so a dialog's focus trap (Create shipment, Add
        // contract) doesn't pull focus back out of the calendar, as Radix Select does.
        modal
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) onBlur?.();
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            id={id}
            disabled={disabled}
            aria-invalid={invalid}
            // The <label> names the button; the picked date is read out as its description.
            aria-describedby={[valueId, describedBy].filter(Boolean).join(" ")}
            aria-haspopup="dialog"
            className={cn(
              "flex h-10 w-full min-w-0 items-center gap-2 rounded-md border border-border bg-background px-3 text-left text-sm text-foreground disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive",
              clearable && value && "pr-10",
            )}
          >
            {clearable && value ? null : (
              // With a date and a Clear button, the icon gives way so the date fits (log filters).
              <CalendarIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            )}
            <span id={valueId} className={cn("truncate", !shown && "text-muted-foreground")}>
              {shown || placeholder}
            </span>
          </button>
        </PopoverTrigger>
        <PopoverContent
          ref={content}
          aria-label="Choose a date"
          // Focus the picked day (or today), not the first button. This runs once the popover's
          // focus trap is in place, so a surrounding dialog can't pull focus back out.
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            content.current?.querySelector<HTMLElement>('[data-day][tabindex="0"]')?.focus();
          }}
        >
          <Calendar
            value={value || undefined}
            today={cairoDateKey(new Date())}
            min={min}
            max={max}
            onSelect={(key) => {
              onChange(key);
              setOpen(false);
            }}
          />
        </PopoverContent>
      </Popover>
      {clearable && value && !disabled ? (
        <button
          type="button"
          aria-label="Clear date"
          className="absolute top-1/2 right-1 inline-flex size-8 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
          onClick={() => {
            onChange("");
            onBlur?.();
          }}
        >
          <XIcon className="size-4" aria-hidden="true" />
        </button>
      ) : null}
    </div>
  );
}

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/u;

/** "9:5" or "905" → "09:05" when it reads as a time; otherwise left as typed. */
export function tidyTime(raw: string): string {
  const t = raw.trim();
  const m = /^(\d{1,2}):?(\d{2})$/u.exec(t) ?? /^(\d{1,2}):(\d)$/u.exec(t);
  if (!m) return t;
  const out = `${m[1]!.padStart(2, "0")}:${m[2]!.padStart(2, "0")}`;
  return TIME.test(out) ? out : t;
}

/** Splits "YYYY-MM-DDTHH:mm" into its day and its typed time. */
export function splitDateTime(value: string): { date: string; time: string } {
  const [date = "", time = ""] = value.split("T");
  return { date, time };
}

export function joinDateTime(date: string, time: string): string {
  return date || time ? `${date}T${time}` : "";
}

export function DateTimePicker({
  id,
  value,
  onChange,
  onBlur,
  min,
  max,
  disabled,
  timeLabel = "Time, 24-hour",
  "aria-invalid": invalid,
  "aria-describedby": describedBy,
}: AriaProps & {
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
  min?: string;
  max?: string;
  disabled?: boolean;
  timeLabel?: string;
}) {
  const { date, time } = splitDateTime(value);
  return (
    <div className="flex gap-2">
      <DatePicker
        id={id}
        value={date}
        min={min}
        max={max}
        disabled={disabled}
        aria-invalid={invalid}
        aria-describedby={describedBy}
        onChange={(d) => onChange(joinDateTime(d, time))}
        onBlur={onBlur}
      />
      <Input
        aria-label={timeLabel}
        aria-invalid={invalid}
        aria-describedby={describedBy}
        className="w-24 shrink-0 tabular-nums"
        inputMode="numeric"
        autoComplete="off"
        placeholder="HH:mm"
        maxLength={5}
        disabled={disabled}
        value={time}
        onChange={(e) => onChange(joinDateTime(date, e.target.value))}
        onBlur={(e) => {
          onChange(joinDateTime(date, tidyTime(e.target.value)));
          onBlur?.();
        }}
      />
    </div>
  );
}

/** DatePicker bound to a react-hook-form field; Field's aria props pass straight through. */
export function FormDatePicker<T extends FieldValues>({
  control,
  name,
  ...rest
}: AriaProps &
  Omit<DatePickerProps, "value" | "onChange" | "onBlur"> & {
    control: Control<T>;
    name: Path<T>;
  }) {
  const { field } = useController({ control, name });
  return (
    <DatePicker
      {...rest}
      value={(field.value as string | null | undefined) ?? ""}
      onChange={field.onChange}
      onBlur={field.onBlur}
    />
  );
}

/** DateTimePicker bound to a react-hook-form field. */
export function FormDateTimePicker<T extends FieldValues>({
  control,
  name,
  ...rest
}: AriaProps & {
  control: Control<T>;
  name: Path<T>;
  disabled?: boolean;
  timeLabel?: string;
}) {
  const { field } = useController({ control, name });
  return (
    <DateTimePicker
      {...rest}
      value={(field.value as string | null | undefined) ?? ""}
      onChange={field.onChange}
      onBlur={field.onBlur}
    />
  );
}
