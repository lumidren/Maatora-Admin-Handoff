// The list part shared by TrucksTab (tasks/T005, P005) and DriversTab (tasks/T011, P006): search,
// "Show archived", archive with a confirmation, and restore. tasks/T013: a truck or driver on a
// Planned / In Progress shipment answers 409 CONFIRM_REQUIRED first; Yes resends with confirm=true.
import type { UseMutationResult, UseQueryResult } from "@tanstack/react-query";
import { MoreHorizontalIcon, PlusIcon, SearchIcon } from "lucide-react";
import * as React from "react";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import type { FleetQuery } from "@/api/fleet";
import type { Page } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

import { showApiError } from "./form";
import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  FieldMessage,
  Pagination,
  SkeletonRows,
} from "./parts";

export interface FleetItem {
  id: number;
  archived_at: string | null;
  version: number;
}

export interface FleetColumn<T> {
  head: string;
  cell: (item: T) => React.ReactNode;
  className?: string;
}

export interface FleetTabProps<T extends FleetItem> {
  kind: "trucks" | "drivers";
  words: { one: string; One: string; empty: string; search: string };
  columns: FleetColumn<T>[];
  /** How a record is named in menus and messages (plates stay inside <bdi>, P005 rule 8). */
  name: (item: T) => React.ReactNode;
  label: (item: T) => string;
  query: FleetQuery;
  onQuery: (q: FleetQuery) => void;
  list: UseQueryResult<Page<T>>;
  archive: UseMutationResult<T, Error, { id: number; confirm: boolean }>;
  restore: UseMutationResult<T, Error, number>;
  onAdd: () => void;
  onEdit: (item: T) => void;
}

export function FleetTab<T extends FleetItem>(p: FleetTabProps<T>) {
  const { words: w, query: q } = p;
  const [typed, setTyped] = useState(q.search);
  const [archiving, setArchiving] = useState<{ item: T; ask?: string } | null>(null);
  // Restore refused because another active record now has the plate or phone (409 ALREADY_EXISTS).
  const [restoreError, setRestoreError] = useState<{ id: number; message: string } | null>(null);

  const archive = (item: T, confirm: boolean) =>
    p.archive.mutate(
      { id: item.id, confirm },
      {
        onSuccess: () => {
          setArchiving(null);
          toast.success(`${w.One} deleted. Turn on "Show archived" to restore it.`);
        },
        onError: (err) => {
          if (err instanceof ApiError && err.code === "CONFIRM_REQUIRED" && !confirm) {
            setArchiving({ item, ask: err.message });
            return;
          }
          setArchiving(null);
          showApiError(err);
        },
      },
    );

  const restore = (item: T) => {
    setRestoreError(null);
    p.restore.mutate(item.id, {
      onSuccess: () => toast.success(`${w.One} restored.`),
      onError: (err) => {
        if (err instanceof ApiError && err.code === "ALREADY_EXISTS") {
          setRestoreError({ id: item.id, message: err.message });
        } else showApiError(err);
      },
    });
  };

  const cols = p.columns.length + 2;
  const first = p.columns[0];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <form
          role="search"
          className="flex min-w-48 flex-1 items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            p.onQuery({ ...q, search: typed.trim(), page: 1 });
          }}
        >
          <Input
            aria-label={w.search}
            placeholder={w.search}
            maxLength={100}
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
          <Button type="submit" aria-label="Search">
            <SearchIcon aria-hidden="true" />
          </Button>
          {q.search ? (
            <Button
              onClick={() => {
                setTyped("");
                p.onQuery({ ...q, search: "", page: 1 });
              }}
            >
              Clear
            </Button>
          ) : null}
        </form>
        <div className="flex items-center gap-2">
          <Switch
            id={`${p.kind}-archived`}
            checked={q.show_archived}
            onCheckedChange={(v) => p.onQuery({ ...q, show_archived: v, page: 1 })}
          />
          <Label htmlFor={`${p.kind}-archived`}>Show archived</Label>
        </div>
        <Button variant="primary" onClick={p.onAdd}>
          <PlusIcon aria-hidden="true" />
          Add {w.one}
        </Button>
      </div>

      {p.list.isError ? (
        <ErrorState message={`Couldn't load the ${p.kind}.`} onRetry={() => p.list.refetch()} />
      ) : p.list.data?.total === 0 ? (
        <EmptyState
          message={
            q.search
              ? `No ${p.kind} match your search.`
              : q.show_archived
                ? `No ${p.kind} yet.`
                : w.empty
          }
          action={
            q.search ? null : (
              <Button className="w-fit bg-background hover:bg-divider" onClick={p.onAdd}>
                Add {w.one}
              </Button>
            )
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                {p.columns.map((c) => (
                  <TableHead key={c.head}>{c.head}</TableHead>
                ))}
                <TableHead>Status</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {p.list.isPending ? (
                <SkeletonRows cols={cols} />
              ) : (
                p.list.data.items.map((item) => (
                  <TableRow key={item.id}>
                    {p.columns.map((c) => (
                      <TableCell key={c.head} className={c.className}>
                        {c.cell(item)}
                        {c === first && restoreError?.id === item.id ? (
                          <FieldMessage
                            id={`${p.kind}-${item.id}-restore`}
                            message={restoreError.message}
                          />
                        ) : null}
                      </TableCell>
                    ))}
                    <TableCell>
                      {item.archived_at ? (
                        <Badge variant="warning">Archived</Badge>
                      ) : (
                        <Badge variant="success">Active</Badge>
                      )}
                    </TableCell>
                    <TableCell className="w-12 text-right">
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            size="icon"
                            variant="ghost"
                            aria-label={`More actions for ${p.label(item)}`}
                          >
                            <MoreHorizontalIcon />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent>
                          {item.archived_at ? (
                            <DropdownMenuItem onSelect={() => restore(item)}>
                              Restore
                            </DropdownMenuItem>
                          ) : (
                            <>
                              <DropdownMenuItem onSelect={() => p.onEdit(item)}>
                                Edit
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                tone="destructive"
                                onSelect={() => setArchiving({ item })}
                              >
                                Delete
                              </DropdownMenuItem>
                            </>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {p.list.data ? (
            <Pagination
              page={p.list.data.page}
              pageSize={p.list.data.page_size}
              total={p.list.data.total}
              onPage={(page) => p.onQuery({ ...q, page })}
            />
          ) : null}
        </>
      )}

      {archiving ? (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setArchiving(null)}
          title={
            archiving.ask ?? (
              <>
                Delete {w.one} {p.name(archiving.item)}?
              </>
            )
          }
          description={
            archiving.ask ? (
              <>
                If you go ahead, {p.name(archiving.item)} stays on that shipment marked Archived
                until you swap it or cancel the shipment.
              </>
            ) : (
              `It's hidden from the list but kept for history. You can restore it from "Show archived".`
            )
          }
          confirmLabel={archiving.ask ? "Yes, delete" : `Delete ${w.one}`}
          busy={p.archive.isPending}
          onConfirm={() => archive(archiving.item, Boolean(archiving.ask))}
        />
      ) : null}
    </div>
  );
}

/** Only the fields that changed, with empty optional text sent as null. */
export function changedFields<T extends Record<string, string | null>>(
  before: T,
  after: T,
): Partial<T> {
  const out: Partial<T> = {};
  for (const key of Object.keys(after) as (keyof T)[]) {
    if (after[key] !== before[key]) out[key] = after[key];
  }
  return out;
}
