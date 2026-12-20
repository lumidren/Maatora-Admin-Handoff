// tasks/T012 · P008 rules 9 and 13: newest first, a status filter, search and a Refresh button.
// The list never updates by itself (no polling, no refetch on focus or reconnect).
import { SearchIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { type ShipmentQuery, useShipments } from "@/api/shipments.api";
import type { ShipmentStatus } from "@/api/types";
import { Input } from "@/components/ui/input";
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
import { formatDateTime } from "@/lib/format";

import {
  ArchivedBadge,
  EmptyState,
  ErrorState,
  Pagination,
  Plate,
  RefreshButton,
  SkeletonRows,
  StatusBadge,
} from "./parts";

const STATUSES: { value: "all" | ShipmentStatus; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "draft", label: "Draft" },
  { value: "planned", label: "Planned" },
  { value: "in_progress", label: "In Progress" },
  { value: "completed", label: "Completed" },
  { value: "cancelled", label: "Cancelled" },
];

export function ShipmentsTable({ companyId }: { companyId?: number }) {
  const [q, setQ] = useState<ShipmentQuery>({ search: "", status: "all", page: 1 });
  const [typed, setTyped] = useState("");
  const list = useShipments(q, companyId);
  const cols = companyId ? 6 : 7;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-4">
        <form
          role="search"
          className="flex min-w-48 flex-1 items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setQ({ ...q, search: typed.trim(), page: 1 });
          }}
        >
          <Input
            aria-label={`Search shipments by code, ${companyId ? "" : "company, "}plate or driver`}
            placeholder={`Search by code, ${companyId ? "" : "company, "}plate or driver`}
            maxLength={100}
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
          <Button type="submit" aria-label="Search">
            <SearchIcon aria-hidden="true" />
          </Button>
        </form>
        <Select
          value={q.status}
          onValueChange={(v) => setQ({ ...q, status: v as ShipmentQuery["status"], page: 1 })}
        >
          <SelectTrigger className="w-44" aria-label="Status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {STATUSES.map((s) => (
              <SelectItem key={s.value} value={s.value}>
                {s.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <RefreshButton
          onRefresh={() => void list.refetch()}
          fetching={list.isFetching}
          updatedAt={list.dataUpdatedAt}
        />
      </div>

      {list.isError ? (
        <ErrorState message="Couldn't load the shipments." onRetry={() => list.refetch()} />
      ) : list.data?.total === 0 ? (
        <EmptyState
          message={
            q.search || q.status !== "all"
              ? "No shipments match your search."
              : companyId
                ? "No shipments yet. Create one from the Shipments page."
                : "No shipments yet."
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Code</TableHead>
                {companyId ? null : <TableHead>Company</TableHead>}
                <TableHead>Truck</TableHead>
                <TableHead>Driver</TableHead>
                <TableHead>Route</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Planned start</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <SkeletonRows cols={cols} />
              ) : (
                list.data.items.map((s) => (
                  <TableRow key={s.id}>
                    <TableCell>
                      <Link
                        to={`/shipments/${s.id}`}
                        className="font-medium underline-offset-4 hover:underline"
                      >
                        {s.code}
                      </Link>
                    </TableCell>
                    {companyId ? null : (
                      <TableCell className="whitespace-normal">
                        {s.company_name ?? (
                          <span className="text-muted-foreground">No company</span>
                        )}
                      </TableCell>
                    )}
                    <TableCell>
                      <span className="flex items-center gap-2">
                        <Plate value={s.truck_plate} />
                        {s.truck_archived ? <ArchivedBadge /> : null}
                      </span>
                    </TableCell>
                    <TableCell>
                      <span className="flex items-center gap-2">
                        {s.driver_name ?? <span className="text-muted-foreground">—</span>}
                        {s.driver_archived ? <ArchivedBadge /> : null}
                      </span>
                    </TableCell>
                    <TableCell className="max-w-56 whitespace-normal">
                      {s.origin || s.destination
                        ? `${s.origin || "—"} → ${s.destination || "—"}`
                        : "—"}
                    </TableCell>
                    <TableCell>
                      <StatusBadge status={s.status} />
                    </TableCell>
                    <TableCell className="text-xs tabular-nums">
                      {formatDateTime(s.planned_start)}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {list.data ? (
            <Pagination
              page={list.data.page}
              pageSize={list.data.page_size}
              total={list.data.total}
              onPage={(page) => setQ({ ...q, page })}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
