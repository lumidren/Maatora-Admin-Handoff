// tasks/T008 · P013: the Activity log. Read-only by design: there are no edit, delete or archive
// controls here, and the API refuses POST, PATCH and DELETE on /activity-log.
import { type ReactNode, useState } from "react";

import { type ActivityLogQuery, EMPTY_LOG_QUERY, useActivityLog } from "@/api/activity-log.api";
import type { ActivityLogItem } from "@/api/types";
import {
  EmptyState,
  ErrorState,
  PageHeader,
  Pagination,
  Plate,
  RefreshButton,
  SkeletonRows,
} from "@/components/parts";
import { DatePicker } from "@/components/DatePicker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDate, formatDateTime, formatTime } from "@/lib/format";

const ALL = "all";

/** "device.fault_reported" → "Device fault reported". */
export function actionLabel(action: string): string {
  const words = action.replace(/[._]/gu, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const STATUS_WORDS: Record<string, string> = {
  draft: "Draft",
  planned: "Planned",
  in_progress: "In Progress",
  completed: "Completed",
  cancelled: "Cancelled",
};

const isPlateKey = (k: string) => k === "plate" || k.endsWith("_plate");

function show(key: string, value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") return "empty";
  if (typeof value === "string") {
    if (isPlateKey(key)) return <Plate value={value} />;
    if (/^\d{4}-\d{2}-\d{2}$/u.test(value)) return formatDate(value);
    if (/^\d{4}-\d{2}-\d{2}T/u.test(value)) return formatDateTime(value);
    return STATUS_WORDS[value] && key.includes("status") ? STATUS_WORDS[value] : value;
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") return String(value);
  return JSON.stringify(value);
}

/** P013 edit diffs name fields the way the forms do, not by their column names. */
const FIELD_NAMES: Record<string, string> = {
  contract_signed_on: "contract signed",
  contract_starts_on: "contract starts",
  contact_name: "contact person",
  is_active: "active",
  origin: "from",
  destination: "to",
  temp_min_c: "minimum temperature",
  temp_max_c: "maximum temperature",
  fault_note: "what's wrong",
};
const field = (k: string) =>
  FIELD_NAMES[k] ??
  (k.endsWith("_id") ? `${k.slice(0, -3).replace(/_/gu, " ")} ID` : k.replace(/_/gu, " "));

/** "Shipment S-107" or "Truck ق ل 3456" when the entry names it, else "Shipment #7". */
function RecordName({ entry }: { entry: ActivityLogItem }) {
  const d = entry.details ?? {};
  const type = entry.record_type.charAt(0).toUpperCase() + entry.record_type.slice(1);
  const code = [d.code, d.shipment_code, d.device_code].find((v) => typeof v === "string");
  if (typeof code === "string")
    return (
      <>
        {type} {code}
      </>
    );
  if (entry.record_type === "truck" && typeof d.plate === "string") {
    return (
      <>
        Truck <Plate value={d.plate} />
      </>
    );
  }
  return (
    <>
      {type} #{entry.record_id}
    </>
  );
}

/** P013: edits show old → new for each changed field; a few actions get a plain sentence. */
export function Details({ entry }: { entry: ActivityLogItem }) {
  const d = entry.details ?? {};
  const changes = d.changes as Record<string, { old: unknown; new: unknown }> | undefined;
  if (changes && typeof changes === "object") {
    return (
      <ul className="flex flex-col gap-1">
        {Object.entries(changes).map(([k, v]) => (
          <li key={k}>
            <span className="text-muted-foreground">{field(k)}:</span> {show(k, v?.old)} →{" "}
            {show(k, v?.new)}
          </li>
        ))}
      </ul>
    );
  }
  if (entry.action === "auth.sign_in_failed") {
    return (
      <>
        <span className="text-muted-foreground">Email typed:</span> {String(d.email ?? "—")}
      </>
    );
  }
  if (entry.action === "shipment.cancelled") {
    return (
      <>
        {String(d.code ?? "")} cancelled. <span className="text-muted-foreground">Reason:</span>{" "}
        {String(d.reason ?? "—")}
      </>
    );
  }
  if ("old_status" in d && "new_status" in d) {
    return (
      <>
        {String(d.code ?? "")} {show("status", d.old_status)} → {show("status", d.new_status)}
      </>
    );
  }
  const entries = Object.entries(d).filter(
    // Internal ids are noise here: the Record column already names the record.
    ([k, v]) => !k.endsWith("_id") && v !== null && typeof v !== "object",
  );
  if (entries.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <ul className="flex flex-col gap-1">
      {entries.slice(0, 6).map(([k, v]) => (
        <li key={k}>
          <span className="text-muted-foreground">{field(k)}:</span> {show(k, v)}
        </li>
      ))}
    </ul>
  );
}

function FilterSelect({
  id,
  label,
  value,
  onChange,
  options,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Select value={value || ALL} onValueChange={(v) => onChange(v === ALL ? "" : v)}>
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>All</SelectItem>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export function ActivityLogPage() {
  const [q, setQ] = useState<ActivityLogQuery>(EMPTY_LOG_QUERY);
  const log = useActivityLog(q);
  const opts = log.data?.filter_options;
  const set = (patch: Partial<ActivityLogQuery>) => setQ({ ...q, ...patch, page: 1 });
  const filtered = q.admin_id || q.action || q.company_id || q.from || q.to;

  return (
    <>
      <PageHeader
        title="Activity log"
        action={
          <RefreshButton
            onRefresh={() => void log.refetch()}
            fetching={log.isFetching}
            updatedAt={log.dataUpdatedAt}
          />
        }
      >
        <p className="text-xs text-muted-foreground">
          Every change any admin made, newest first. Entries can't be edited or deleted.
        </p>
      </PageHeader>

      <div className="grid grid-cols-2 items-end gap-4 lg:grid-cols-5">
        <FilterSelect
          id="log-admin"
          label="Admin"
          value={q.admin_id}
          onChange={(v) => set({ admin_id: v })}
          options={(opts?.admins ?? []).map((a) => ({ value: String(a.id), label: a.full_name }))}
        />
        <FilterSelect
          id="log-action"
          label="Action"
          value={q.action}
          onChange={(v) => set({ action: v })}
          options={(opts?.actions ?? []).map((a) => ({ value: a, label: actionLabel(a) }))}
        />
        <FilterSelect
          id="log-company"
          label="Company"
          value={q.company_id}
          onChange={(v) => set({ company_id: v })}
          options={(opts?.companies ?? []).map((c) => ({ value: String(c.id), label: c.name }))}
        />
        <div className="flex flex-col gap-2">
          <Label htmlFor="log-from">From</Label>
          <DatePicker
            id="log-from"
            value={q.from}
            max={q.to || undefined}
            placeholder="Any date"
            clearable
            onChange={(v) => set({ from: v })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="log-to">To</Label>
          <DatePicker
            id="log-to"
            value={q.to}
            min={q.from || undefined}
            placeholder="Any date"
            clearable
            onChange={(v) => set({ to: v })}
          />
        </div>
      </div>
      {filtered ? (
        <Button className="w-fit" onClick={() => setQ(EMPTY_LOG_QUERY)}>
          Clear filters
        </Button>
      ) : null}

      {log.isError ? (
        <ErrorState message="Couldn't load the activity log." onRetry={() => log.refetch()} />
      ) : log.data?.total === 0 ? (
        <EmptyState
          message={filtered ? "No activity entries match your filters" : "No activity yet."}
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Time</TableHead>
                <TableHead>Admin</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>Record</TableHead>
                <TableHead>Company</TableHead>
                <TableHead>Details</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {log.isPending ? (
                <SkeletonRows cols={6} rows={8} />
              ) : (
                log.data.items.map((entry) => (
                  <TableRow key={entry.id}>
                    <TableCell className="tabular-nums">
                      {formatDate(entry.occurred_at)}
                      <span className="block text-xs text-muted-foreground">
                        {formatTime(entry.occurred_at)}
                      </span>
                    </TableCell>
                    <TableCell className="whitespace-normal">
                      {entry.admin_name ?? (entry.admin_id === null ? "System" : "Unknown")}
                    </TableCell>
                    <TableCell>
                      <Badge variant={entry.action.includes("failed") ? "warning" : "neutral"}>
                        {actionLabel(entry.action)}
                      </Badge>
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      <RecordName entry={entry} />
                    </TableCell>
                    <TableCell className="whitespace-normal">{entry.company_name ?? "—"}</TableCell>
                    <TableCell className="max-w-96 min-w-56 text-xs whitespace-normal">
                      <Details entry={entry} />
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {log.data ? (
            <Pagination
              page={q.page}
              pageSize={log.data.page_size}
              total={log.data.total}
              onPage={(page) => setQ({ ...q, page })}
            />
          ) : null}
        </>
      )}
    </>
  );
}
