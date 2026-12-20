// tasks/T007 · P014: device alerts for this company. An alert opens when an installed device is
// reported Fault, and resolves when the device is repaired or archived in Device stock.
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import {
  type AlertFilter,
  INSTALL_PAGE_SIZE,
  useAlerts,
  useInstallationMutations,
} from "@/api/installations.api";
import type { DeviceAlert } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { formatDate, formatDateTime } from "@/lib/format";

import { showApiError } from "./form";
import { EmptyState, ErrorState, Pagination, Plate, SkeletonRows } from "./parts";

const FILTERS: { value: AlertFilter; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "resolved", label: "Resolved" },
  { value: "all", label: "All" },
];

/**
 * P014 rule 2: the Device ID links to Device stock. URLSearchParams encodes it, so a Device ID
 * with "&", "?" or "#" can't add parameters; resolved alerts also show archived devices.
 */
export function stockLink(a: Pick<DeviceAlert, "device_code" | "status">): string {
  const qs = new URLSearchParams({ search: a.device_code });
  if (a.status === "resolved") qs.set("show_archived", "true");
  return `/stock?${qs.toString()}`;
}

export function AlertsTab({ companyId }: { companyId: number }) {
  const [status, setStatus] = useState<AlertFilter>("open");
  const [page, setPage] = useState(1);
  const list = useAlerts(companyId, status, page);
  const m = useInstallationMutations(companyId);

  const acknowledge = (a: DeviceAlert) =>
    m.acknowledge.mutate(a.id, {
      onSuccess: () => toast.success(`Alert for ${a.device_code} acknowledged.`),
      onError: (err) => showApiError(err),
    });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Select
          value={status}
          onValueChange={(v) => {
            setStatus(v as AlertFilter);
            setPage(1);
          }}
        >
          <SelectTrigger className="w-44" aria-label="Alert status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {FILTERS.map((f) => (
              <SelectItem key={f.value} value={f.value}>
                {f.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <p className="text-xs text-muted-foreground">
          Alerts are device faults only. Temperature readings outside the limits show on the
          shipment's live data, not here.
        </p>
      </div>

      {list.isError ? (
        <ErrorState message="Couldn't load the alerts." onRetry={() => list.refetch()} />
      ) : list.data?.total === 0 ? (
        <EmptyState
          message={
            status === "open"
              ? "No open alerts. An alert opens when an installed device is reported Fault."
              : "No alerts to show."
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Device ID</TableHead>
                <TableHead>Truck</TableHead>
                <TableHead>Fault date</TableHead>
                <TableHead>What's wrong</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Acknowledged</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <SkeletonRows cols={6} rows={2} />
              ) : (
                list.data.items.map((a) => (
                  <TableRow key={a.id}>
                    <TableCell>
                      <Link to={stockLink(a)} className="font-medium underline underline-offset-4">
                        {a.device_code}
                      </Link>
                    </TableCell>
                    <TableCell>
                      <Plate value={a.truck_plate} />
                    </TableCell>
                    <TableCell>{formatDate(a.fault_on)}</TableCell>
                    <TableCell className="max-w-80 whitespace-normal">{a.fault_note}</TableCell>
                    <TableCell>
                      <Badge variant={a.status === "open" ? "destructive" : "neutral"}>
                        {a.status === "open" ? "Open" : "Resolved"}
                      </Badge>
                      {a.resolved_at ? (
                        <span className="block text-xs text-muted-foreground">
                          {formatDateTime(a.resolved_at)}
                        </span>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      {a.acknowledged_at ? (
                        <>
                          {a.acknowledged_by_name ?? "—"}
                          <span className="block text-xs text-muted-foreground tabular-nums">
                            {formatDateTime(a.acknowledged_at)}
                          </span>
                        </>
                      ) : a.status === "open" ? (
                        <Button
                          size="sm"
                          onClick={() => acknowledge(a)}
                          disabled={m.acknowledge.isPending}
                        >
                          Acknowledge
                          <span className="sr-only"> alert for {a.device_code}</span>
                        </Button>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {list.data ? (
            <Pagination
              page={page}
              pageSize={INSTALL_PAGE_SIZE}
              total={list.data.total}
              onPage={setPage}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
