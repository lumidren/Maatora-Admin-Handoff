// P012 formats: dates "10 Dec 2026", 24-hour Cairo time "14:05",
// temperature "5.5 °C", money "EGP 1,250.00".
const CAIRO = "Africa/Cairo";

// Fixed 3-letter months: browsers differ ("Sep" vs "Sept"), P012 says "10 Dec 2026".
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dateParts = new Intl.DateTimeFormat("en-CA", {
  day: "numeric",
  month: "numeric",
  year: "numeric",
  timeZone: CAIRO,
});
const dateFmt = {
  format(d: Date) {
    const p = dateParts.formatToParts(d);
    const get = (t: string) => Number(p.find((x) => x.type === t)?.value ?? 0);
    return `${get("day")} ${MONTHS[get("month") - 1]} ${get("year")}`;
  },
};
const timeFmt = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: CAIRO,
});

/** A calendar date stored as YYYY-MM-DD (no time zone shift). */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T12:00:00Z`) : new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : dateFmt.format(d);
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : timeFmt.format(d);
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return `${formatDate(value)}, ${formatTime(value)}`;
}

/** Temperatures arrive as decimal strings like "5.5" or "-18.0" (numeric, tdrs/T002). */
export function formatTemp(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(n)) return "—";
  return `${n.toFixed(1).replace(/\.0$/, "")} °C`;
}

/** "-18.0" → "-18", "5.5" → "5.5": a temperature string as the form shows it. */
export function tempInput(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const n = Number(value);
  return Number.isNaN(n) ? "" : String(n);
}

const moneyFmt = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Money arrives as a decimal string (numeric(12,2), tdrs/T002). */
export function formatMoney(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = typeof value === "number" ? value : Number(value);
  return Number.isNaN(n) ? "—" : `EGP ${moneyFmt.format(n)}`;
}

/** The YYYY-MM-DD date in Cairo for a given instant (used for the 7-day window). */
export function cairoDateKey(d: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: CAIRO,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
  return parts;
}

/** Converts an ISO instant to the value a datetime-local input expects, in Cairo time. */
export function toCairoInput(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const p = new Intl.DateTimeFormat("en-CA", {
    timeZone: CAIRO,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const get = (t: string) => p.find((x) => x.type === t)?.value ?? "00";
  const hour = get("hour") === "24" ? "00" : get("hour");
  return `${get("year")}-${get("month")}-${get("day")}T${hour}:${get("minute")}`;
}

/** Converts a datetime-local value typed in Cairo time to an ISO instant. */
export function fromCairoInput(local: string): string | null {
  if (!local) return null;
  const asUtc = new Date(`${local}:00Z`);
  if (Number.isNaN(asUtc.getTime())) return null;
  // Find Cairo's offset at that moment and shift back.
  const cairoAsUtc = new Date(toCairoInput(asUtc.toISOString()) + ":00Z");
  const offset = cairoAsUtc.getTime() - asUtc.getTime();
  return new Date(asUtc.getTime() - offset).toISOString();
}
