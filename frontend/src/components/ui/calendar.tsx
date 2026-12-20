import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import * as React from "react";

import { cn } from "@/lib/utils";

// components.md "Date and time picker": a keyboard-navigable calendar grid (WAI-ARIA date picker
// pattern). Built here on plain buttons because tdrs/T006 lists no calendar package.
// Dates are "YYYY-MM-DD" strings, worked out in UTC so no time zone can shift a day.
// Weeks start on Saturday, as in Egypt. Keys: arrows move a day or a week, Home/End go to the
// start/end of the week, PageUp/PageDown move a month (with Shift, a year), Enter/Space pick.

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];
const WEEKDAYS = [
  { short: "Sa", long: "Saturday" },
  { short: "Su", long: "Sunday" },
  { short: "Mo", long: "Monday" },
  { short: "Tu", long: "Tuesday" },
  { short: "We", long: "Wednesday" },
  { short: "Th", long: "Thursday" },
  { short: "Fr", long: "Friday" },
];

const DATE_KEY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** "2026-12-10" → a Date at 00:00 UTC, or null when it isn't a real date. */
export function parseDateKey(key: string | undefined | null): Date | null {
  const m = key ? DATE_KEY.exec(key) : null;
  if (!m) return null;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.getUTCMonth() === Number(m[2]) - 1 ? d : null;
}

export function toDateKey(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`;
}

export function addDays(key: string, days: number): string {
  const d = parseDateKey(key) ?? new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return toDateKey(d);
}

/** Same day in another month, or that month's last day ("31 Jan" + 1 month → "28 Feb"). */
export function addMonths(key: string, months: number): string {
  const d = parseDateKey(key) ?? new Date();
  const target = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + months, 1));
  const lastDay = new Date(
    Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0),
  ).getUTCDate();
  target.setUTCDate(Math.min(d.getUTCDate(), lastDay));
  return toDateKey(target);
}

/** Column 0 is Saturday. */
const column = (d: Date) => (d.getUTCDay() + 1) % 7;

/** "10 December 2026", what a screen reader hears for each day. */
export function longDate(key: string): string {
  const d = parseDateKey(key);
  return d ? `${d.getUTCDate()} ${MONTH_NAMES[d.getUTCMonth()]} ${d.getUTCFullYear()}` : key;
}

const clamp = (key: string, min?: string, max?: string) =>
  min && key < min ? min : max && key > max ? max : key;

export function Calendar({
  value,
  onSelect,
  today,
  min,
  max,
  autoFocus = false,
  className,
}: {
  /** The picked day, "YYYY-MM-DD". */
  value?: string;
  onSelect: (key: string) => void;
  /** Today in Cairo, "YYYY-MM-DD"; it gets a ring. */
  today: string;
  min?: string;
  max?: string;
  /** Put focus on the picked day (or today) when the calendar opens. */
  autoFocus?: boolean;
  className?: string;
}) {
  const [focused, setFocused] = React.useState(() =>
    clamp(parseDateKey(value) ? value! : today, min, max),
  );
  const grid = React.useRef<HTMLDivElement>(null);
  const moveFocus = React.useRef(autoFocus);

  // After a key moves the focused day (maybe into another month), focus its button.
  React.useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    grid.current?.querySelector<HTMLButtonElement>(`[data-day="${focused}"]`)?.focus();
  }, [focused]);

  const view = parseDateKey(focused)!;
  const year = view.getUTCFullYear();
  const month = view.getUTCMonth();
  const first = new Date(Date.UTC(year, month, 1));
  const daysInMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const lead = column(first);
  const cells: (string | null)[] = [
    ...Array.from({ length: lead }, () => null),
    ...Array.from({ length: daysInMonth }, (_, i) =>
      toDateKey(new Date(Date.UTC(year, month, i + 1))),
    ),
  ];
  while (cells.length % 7 !== 0) cells.push(null);
  const weeks = Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
  const outside = (key: string) => Boolean((min && key < min) || (max && key > max));

  const go = (key: string) => {
    moveFocus.current = true;
    setFocused(key);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    const col = column(parseDateKey(focused)!);
    const moves: Record<string, () => string> = {
      ArrowLeft: () => addDays(focused, -1),
      ArrowRight: () => addDays(focused, 1),
      ArrowUp: () => addDays(focused, -7),
      ArrowDown: () => addDays(focused, 7),
      Home: () => addDays(focused, -col),
      End: () => addDays(focused, 6 - col),
      PageUp: () => addMonths(focused, e.shiftKey ? -12 : -1),
      PageDown: () => addMonths(focused, e.shiftKey ? 12 : 1),
    };
    const move = moves[e.key];
    if (!move) return;
    e.preventDefault();
    go(move());
  };

  const title = `${MONTH_NAMES[month]} ${year}`;
  return (
    <div className={cn("flex flex-col gap-3", className)}>
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          aria-label="Previous month"
          className="inline-flex size-8 items-center justify-center rounded-md hover:bg-muted"
          onClick={() => setFocused(addMonths(focused, -1))}
        >
          <ChevronLeftIcon className="size-4" aria-hidden="true" />
        </button>
        <p className="text-sm font-medium" aria-live="polite">
          {title}
        </p>
        <button
          type="button"
          aria-label="Next month"
          className="inline-flex size-8 items-center justify-center rounded-md hover:bg-muted"
          onClick={() => setFocused(addMonths(focused, 1))}
        >
          <ChevronRightIcon className="size-4" aria-hidden="true" />
        </button>
      </div>
      <div ref={grid} role="grid" aria-label={title} onKeyDown={onKeyDown}>
        <div role="row" className="grid grid-cols-7">
          {WEEKDAYS.map((w) => (
            <div
              key={w.short}
              role="columnheader"
              aria-label={w.long}
              className="flex size-9 items-center justify-center text-xs text-muted-foreground"
            >
              {w.short}
            </div>
          ))}
        </div>
        {weeks.map((week, i) => (
          <div key={i} role="row" className="grid grid-cols-7">
            {week.map((key, j) =>
              key === null ? (
                <div key={j} role="gridcell" />
              ) : (
                <div key={key} role="gridcell" aria-selected={key === value}>
                  <button
                    type="button"
                    data-day={key}
                    tabIndex={key === focused ? 0 : -1}
                    aria-label={longDate(key)}
                    aria-current={key === today ? "date" : undefined}
                    aria-disabled={outside(key) || undefined}
                    onClick={() => {
                      if (outside(key)) return;
                      setFocused(key);
                      onSelect(key);
                    }}
                    onFocus={() => setFocused(key)}
                    className={cn(
                      "inline-flex size-9 items-center justify-center rounded-md text-sm tabular-nums hover:bg-muted",
                      key === today && key !== value && "border border-border font-medium",
                      key === value && "bg-primary text-primary-foreground hover:bg-primary/85",
                      outside(key) &&
                        "cursor-not-allowed text-muted-foreground opacity-50 hover:bg-transparent",
                    )}
                  >
                    {parseDateKey(key)!.getUTCDate()}
                  </button>
                </div>
              ),
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
