// tasks/T009 · P011: live data for an In Progress shipment, refreshed every 30 seconds while the
// page is open. Fixed layout so values update without the page jumping. Readings outside the
// limits are highlighted here only; they never create Alerts (P014 rule 3).
import type { ReactNode } from "react";

import { isNotInProgress, LIVE_POLL_MS, useLiveReading } from "@/api/live.api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime, formatTemp } from "@/lib/format";
import { cn } from "@/lib/utils";

import { ErrorState } from "./parts";

function Cell({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-h-12 flex-col gap-1">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm tabular-nums">{children}</dd>
    </div>
  );
}

/** "low_battery" → "Low battery". */
const words = (v: string) => {
  const t = v.replace(/_/gu, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

/** Five decimals is about one metre: enough to find a truck. */
const coord = (v: string | number) => {
  const n = Number(v);
  return Number.isNaN(n) ? String(v) : n.toFixed(5);
};

export function LiveReadingPanel({ shipmentId }: { shipmentId: number }) {
  const live = useLiveReading(shipmentId, true);
  const d = live.data;
  const notInProgress = live.isError && isNotInProgress(live.error);
  // Screen readers hear only what matters when it changes, not every 30-second check.
  const spoken =
    d?.device && d.reading
      ? `Temperature ${formatTemp(d.reading.temperature_c)}${d.out_of_range ? ", out of range" : ""}${d.is_offline ? ", device offline" : ""}.`
      : "";

  return (
    <Card aria-busy={live.isFetching}>
      <p className="sr-only" aria-live="polite">
        {spoken}
      </p>
      <CardHeader>
        <CardTitle>Live data</CardTitle>
        <span className="text-xs text-muted-foreground">
          Updates every {LIVE_POLL_MS / 1000} seconds while this page is open
          {d ? `, last checked ${formatDateTime(d.checked_at)}` : ""}.
        </span>
      </CardHeader>
      <CardContent>
        {notInProgress ? (
          <p className="text-sm text-muted-foreground">
            Live data is only shown while the shipment is In Progress.
          </p>
        ) : live.isError && !d ? (
          <ErrorState message="Couldn't load the live data." onRetry={() => live.refetch()} />
        ) : !d ? (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3" aria-hidden="true">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : d.device === null ? (
          <p className="text-sm">No device installed</p>
        ) : (
          <div className="flex flex-col gap-4">
            {live.isError ? (
              // A failed check keeps the last good reading on screen (TanStack keeps data) and
              // stops polling (live.api.ts) until Retry, so the admin is told and can retry.
              <div role="status" className="flex flex-wrap items-center gap-3 text-xs text-warning">
                Couldn't check for a new reading. Showing the last one.
                <Button size="sm" onClick={() => void live.refetch()}>
                  Retry
                </Button>
              </div>
            ) : null}
            <dl className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <Cell label="Temperature">
                <span className="flex flex-wrap items-center gap-2">
                  <span
                    className={cn(
                      "text-lg font-bold",
                      d.out_of_range && d.reading && "text-destructive",
                    )}
                  >
                    {d.reading ? formatTemp(d.reading.temperature_c) : "—"}
                  </span>
                  {d.is_offline ? <Badge variant="warning">Offline</Badge> : null}
                  {d.out_of_range && d.reading ? (
                    <Badge variant="destructive">Out of range</Badge>
                  ) : d.reading && !d.is_offline ? (
                    <Badge variant="success">In range</Badge>
                  ) : null}
                </span>
                <span className="block text-xs text-muted-foreground">
                  Limits {formatTemp(d.temp_min_c)} to {formatTemp(d.temp_max_c)}
                </span>
              </Cell>
              <Cell label="Reading time">
                {d.reading ? formatDateTime(d.reading.recorded_at) : "No readings received yet"}
              </Cell>
              <Cell label="Device">
                {d.device.code}
                <span className="block text-xs text-muted-foreground">
                  {d.device.model} · SN {d.device.serial_number}
                </span>
              </Cell>
              <Cell label="Location">
                {d.reading ? (
                  <>
                    {coord(d.reading.latitude)}, {coord(d.reading.longitude)}
                    <span className="block text-xs text-muted-foreground">Latitude, longitude</span>
                  </>
                ) : (
                  "—"
                )}
              </Cell>
              <Cell label="Device status">
                {d.reading?.device_status ? words(d.reading.device_status) : "—"}
              </Cell>
              <Cell label="Warnings">
                {d.warnings.length > 0 ? (
                  <ul className="flex flex-col gap-1">
                    {d.warnings.map((w) => (
                      <li key={w} className="text-warning">
                        {w}
                      </li>
                    ))}
                  </ul>
                ) : (
                  "None"
                )}
              </Cell>
            </dl>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
