// tasks/T014 · P010: four stat cards and one bar chart for the last 7 calendar days in Cairo time.
// Loads when the tab opens; after that it changes only when Refresh is clicked.
import type { ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { useCompanyActivity } from "@/api/activity.api";
import type { CompanyActivity, ShipmentStatus } from "@/api/types";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/format";

import { ErrorState, RefreshButton, shipmentStatusLabel } from "./parts";

const ORDER: ShipmentStatus[] = ["draft", "planned", "in_progress", "completed", "cancelled"];

// Status colours only for status series (tokens.md charts). Planned and Completed are neutral
// statuses, so they take the black-to-grey chart tokens.
const FILL: Record<ShipmentStatus, string> = {
  draft: "var(--color-warning)",
  planned: "var(--color-chart-2)",
  in_progress: "var(--color-success)",
  completed: "var(--color-chart-1)",
  cancelled: "var(--color-destructive)",
};

function StatCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Card tone="muted" className="gap-2">
      <span className="text-xs text-muted-foreground">{label}</span>
      {children}
    </Card>
  );
}

const big = "text-2xl font-bold tabular-nums";
const shortDay = (iso: string) => formatDate(iso).replace(/ \d{4}$/u, "");

export function ActivityTab({ companyId }: { companyId: number }) {
  const q = useCompanyActivity(companyId);

  if (q.isError)
    return <ErrorState message="Couldn't load the last 7 days." onRetry={() => q.refetch()} />;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2 className="text-lg font-bold">
          {q.data
            ? `Last 7 days: ${formatDate(q.data.window_start)} to ${formatDate(q.data.window_end)}`
            : "Last 7 days"}
        </h2>
        <RefreshButton
          onRefresh={() => void q.refetch()}
          fetching={q.isFetching}
          updatedAt={q.dataUpdatedAt}
        />
      </div>
      {q.isPending ? (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4" aria-busy="true">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-28 rounded-lg" />
          ))}
          <Skeleton className="col-span-2 h-72 rounded-lg lg:col-span-4" />
        </div>
      ) : (
        <Stats a={q.data} />
      )}
    </div>
  );
}

function Stats({ a }: { a: CompanyActivity }) {
  const total = ORDER.reduce((n, s) => n + a.shipments_by_status[s], 0);
  const nothing =
    total === 0 &&
    a.readings_out_of_limits === 0 &&
    a.trucks_with_data === 0 &&
    a.devices_online + a.devices_offline === 0;

  return (
    <>
      {nothing ? (
        <p className="text-sm text-muted-foreground">No activity in the last 7 days</p>
      ) : null}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard label="Shipments by status">
          <span className={big}>{total}</span>
          <ul className="flex flex-col gap-1 text-xs">
            {ORDER.map((s) => (
              <li key={s} className="flex justify-between gap-2">
                <span>{shipmentStatusLabel(s)}</span>
                <span className="tabular-nums">{a.shipments_by_status[s]}</span>
              </li>
            ))}
          </ul>
        </StatCard>
        <StatCard label="Readings outside the limits">
          <span className={big}>{a.readings_out_of_limits}</span>
        </StatCard>
        <StatCard label="Trucks that sent data">
          <span className={big}>{a.trucks_with_data}</span>
        </StatCard>
        <StatCard label="Devices online or offline (now)">
          <span className={big}>
            {a.devices_online}{" "}
            <span className="text-sm font-normal text-muted-foreground">online</span>{" "}
            {a.devices_offline}{" "}
            <span className="text-sm font-normal text-muted-foreground">offline</span>
          </span>
          <span className="text-xs text-muted-foreground">
            Online means a reading in the last 4 minutes.
          </span>
        </StatCard>
      </div>

      <Card>
        <h3 className="text-base font-bold">Shipments per day, by planned start</h3>
        {/* The SVG is hidden from screen readers; the table below repeats the numbers (tdrs/T006). */}
        <div aria-hidden="true" className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={a.daily.map((d) => ({ ...d, label: shortDay(d.date) }))}>
              <CartesianGrid vertical={false} stroke="var(--color-divider)" />
              <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize="var(--text-xs)" />
              <YAxis
                allowDecimals={false}
                tickLine={false}
                axisLine={false}
                width={32}
                fontSize="var(--text-xs)"
              />
              {/* Hover shows each day's numbers; the table below has them for screen readers. */}
              <Tooltip
                cursor={{ fill: "var(--color-muted)" }}
                itemSorter={(item) => ORDER.indexOf(item.dataKey as ShipmentStatus)}
                formatter={(value, name) => [value, shipmentStatusLabel(name as ShipmentStatus)]}
              />
              {ORDER.map((s) => (
                <Bar key={s} dataKey={s} stackId="day" fill={FILL[s]} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
        <ul aria-hidden="true" className="flex flex-wrap gap-4 text-xs">
          {ORDER.map((s) => (
            <li key={s} className="flex items-center gap-2">
              <span className="size-3 rounded-sm" style={{ background: FILL[s] }} />
              {shipmentStatusLabel(s)}
            </li>
          ))}
        </ul>
        <table className="sr-only">
          <caption>Shipments per day by status</caption>
          <thead>
            <tr>
              <th scope="col">Day</th>
              {ORDER.map((s) => (
                <th key={s} scope="col">
                  {shipmentStatusLabel(s)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {a.daily.map((d) => (
              <tr key={d.date}>
                <th scope="row">{formatDate(d.date)}</th>
                {ORDER.map((s) => (
                  <td key={s}>{d[s]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
