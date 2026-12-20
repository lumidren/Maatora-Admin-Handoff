// Dashboard parts from engineering/design-system/components.md, built from the shadcn base parts.
import { ChevronLeftIcon, ChevronRightIcon, RefreshCwIcon } from "lucide-react";
import * as React from "react";

import type { ShipmentStatus } from "@/api/types";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { TableCell, TableRow } from "@/components/ui/table";
import { formatTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { splitPlate } from "@/schemas/plate";

/**
 * P005 rule 8, P012: an Arabic plate inside the English layout keeps its order,
 * with each letter set apart as on the truck. Windows draws Arabic in a smaller
 * fallback face than Inter's digits, so the letters are scaled up to match.
 */
export function Plate({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-muted-foreground">—</span>;
  const parts = splitPlate(value);
  return (
    <bdi dir="rtl" lang="ar" className="whitespace-nowrap">
      {parts ? (
        <>
          <span className="text-(length:--plate-letter-scale) leading-none">{parts.letters}</span>
          {"\u00A0"}
          {parts.digits}
        </>
      ) : (
        value
      )}
    </bdi>
  );
}

const SHIPMENT: Record<
  ShipmentStatus,
  { label: string; variant: "neutral" | "success" | "warning" | "destructive" }
> = {
  draft: { label: "Draft", variant: "warning" },
  planned: { label: "Planned", variant: "neutral" },
  in_progress: { label: "In Progress", variant: "success" },
  completed: { label: "Completed", variant: "neutral" },
  cancelled: { label: "Cancelled", variant: "destructive" },
};

export const shipmentStatusLabel = (s: ShipmentStatus) => SHIPMENT[s].label;

export function StatusBadge({ status }: { status: ShipmentStatus }) {
  const s = SHIPMENT[status];
  return <Badge variant={s.variant}>{s.label}</Badge>;
}

export function ActiveBadge({ active }: { active: boolean }) {
  return <Badge variant={active ? "success" : "neutral"}>{active ? "Active" : "Inactive"}</Badge>;
}

export function ArchivedBadge() {
  return <Badge variant="warning">Archived</Badge>;
}

/** Sets the browser tab title, so open tabs can be told apart. */
export function useDocumentTitle(title: string) {
  React.useEffect(() => {
    document.title = `${title} · Maatora Admin`;
  }, [title]);
}

export function PageHeader({
  title,
  documentTitle,
  action,
  children,
}: {
  title: React.ReactNode;
  /** The browser tab title when `title` isn't plain text. */
  documentTitle?: string;
  action?: React.ReactNode;
  children?: React.ReactNode;
}) {
  useDocumentTitle(documentTitle ?? (typeof title === "string" ? title : "Maatora Admin"));
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex flex-col gap-1">
        <h1 className="text-xl font-bold">{title}</h1>
        {children}
      </div>
      {action}
    </div>
  );
}

export function EmptyState({ message, action }: { message: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg bg-muted p-6">
      <p className="text-sm">{message}</p>
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-lg bg-destructive-subtle p-6"
    >
      <p className="text-sm text-destructive">{message}</p>
      <Button size="sm" className="bg-background hover:bg-divider" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}

/** usage.md: grey skeleton rows in the shape of the content, never a spinner alone. */
export function SkeletonRows({ cols, rows = 5 }: { cols: number; rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, r) => (
        <TableRow key={r} aria-busy="true">
          {Array.from({ length: cols }, (_, c) => (
            <TableCell key={c}>
              <Skeleton className="h-4 w-24" />
            </TableCell>
          ))}
        </TableRow>
      ))}
    </>
  );
}

/** components.md RefreshButton: loads on click, spins while loading, shows the last load time. */
export function RefreshButton({
  onRefresh,
  fetching,
  updatedAt,
}: {
  onRefresh: () => void;
  fetching: boolean;
  updatedAt: number;
}) {
  return (
    <div className="flex items-center gap-3">
      {updatedAt > 0 ? (
        <span className="text-xs text-muted-foreground">
          Loaded at {formatTime(new Date(updatedAt).toISOString())}
        </span>
      ) : null}
      <Button size="sm" onClick={onRefresh} disabled={fetching}>
        <RefreshCwIcon className={cn(fetching && "animate-spin")} aria-hidden="true" />
        Refresh
      </Button>
    </div>
  );
}

/** components.md ConfirmDialog: names the record and states the consequence in one line. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  cancelLabel = "Keep it",
  tone = "destructive",
  onConfirm,
  busy,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: React.ReactNode;
  description: React.ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  /** usage.md rule 2: red only for actions that remove or end something. */
  tone?: "destructive" | "primary";
  onConfirm: () => void;
  busy?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogTitle>{title}</AlertDialogTitle>
        <AlertDialogDescription>{description}</AlertDialogDescription>
        {children}
        <AlertDialogFooter>
          <AlertDialogCancel>{cancelLabel}</AlertDialogCancel>
          <AlertDialogAction
            className={tone === "primary" ? buttonVariants({ variant: "primary" }) : undefined}
            disabled={busy}
            onClick={(e) => {
              e.preventDefault();
              onConfirm();
            }}
          >
            {confirmLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** 409 EDIT_CONFLICT (tdrs/T003): someone saved first; reload to see their version. */
export function ConflictNotice({ what, onReload }: { what: string; onReload: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-md bg-warning-subtle p-4"
    >
      <p className="text-sm text-warning">
        Someone else changed this {what} while you were editing. Reload to see their changes.
      </p>
      <Button size="sm" onClick={onReload}>
        Reload
      </Button>
    </div>
  );
}

/** components.md ConflictMessage and field errors: the message sits under its field. */
export function FieldMessage({ id, message }: { id: string; message?: string }) {
  if (!message) return null;
  return (
    <p id={id} role="alert" className="text-xs text-destructive">
      {message}
    </p>
  );
}

export function Pagination({
  page,
  pageSize,
  total,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (p: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total === 0) return null;
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-4">
      <span className="text-xs text-muted-foreground tabular-nums">
        {from}–{to} of {total}
      </span>
      <div className="flex items-center gap-2">
        <Button
          size="icon"
          variant="ghost"
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeftIcon />
        </Button>
        <span className="text-xs tabular-nums">
          Page {page} of {pages}
        </span>
        <Button
          size="icon"
          variant="ghost"
          aria-label="Next page"
          disabled={page >= pages}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRightIcon />
        </Button>
      </div>
    </nav>
  );
}
