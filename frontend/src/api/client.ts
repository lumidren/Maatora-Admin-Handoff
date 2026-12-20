// Layer 2 (frontend actions): the only code that calls the server (engineering/architecture.md).
// Native fetch, same-origin HttpOnly cookie, typed error envelope (tdrs/T003).
import type { ErrorCode, ErrorEnvelope, FieldError } from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly code: ErrorCode;
  readonly details: unknown;

  constructor(status: number, code: ErrorCode, message: string, details: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /**
   * Field messages as { field: message }. The backend sends either a list of
   * { loc, msg, type } (422) or an object naming one field, like { field: "truck_id" } (409).
   */
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    if (Array.isArray(this.details)) {
      for (const item of this.details as FieldError[]) {
        const key = item?.loc?.at(-1);
        if (key !== undefined && item.msg) out[String(key)] = cleanMessage(item.msg);
      }
    } else if (this.details && typeof this.details === "object") {
      const field = (this.details as { field?: unknown }).field;
      if (typeof field === "string") out[field] = this.message;
    }
    return out;
  }
}

/** Pydantic prefixes custom messages with "Value error, "; the admin only needs the reason. */
function cleanMessage(msg: string): string {
  const m = msg.replace(/^Value error, /u, "");
  return m.charAt(0).toUpperCase() + m.slice(1);
}

export type Query = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  query?: Query;
  json?: unknown;
  form?: FormData;
  /** Extra request headers, like X-Requested-With for the live data route (tdrs/T005). */
  headers?: Record<string, string>;
  /** Lets the live panel abort an in-flight poll when the admin leaves (tasks/T009). */
  signal?: AbortSignal;
}

type AuthListener = (code: ErrorCode) => void;
let onUnauthenticated: AuthListener | null = null;

/** main.tsx registers the global 401 handler (tasks/T003: clear the cache, go to /sign-in). */
export function setUnauthenticatedHandler(fn: AuthListener | null) {
  onUnauthenticated = fn;
}

export async function api<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const method = opts.method ?? "GET";
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const url = `/api/v1${path}${qs.size ? `?${qs}` : ""}`;
  const headers: Record<string, string> = { Accept: "application/json", ...opts.headers };
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.json);
  }

  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers,
      body,
      credentials: "same-origin",
      signal: opts.signal,
    });
  } catch (e) {
    if (opts.signal?.aborted) throw e;
    throw new ApiError(
      0,
      "INTERNAL_ERROR",
      "Couldn't reach the server. Check the connection and try again.",
      null,
    );
  }

  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (res.ok) return parsed as T;

  const err = (parsed as Partial<ErrorEnvelope> | null)?.error;
  const error = new ApiError(
    res.status,
    err?.code ?? "INTERNAL_ERROR",
    err?.message ?? "Something went wrong. Try again.",
    err?.details ?? null,
  );
  // The sign-in call itself answers 401 for a wrong password; that is not a lost session.
  if (res.status === 401 && path !== "/auth/login") onUnauthenticated?.(error.code);
  throw error;
}
