// tasks/T012 (details, Plan / Back to draft) and tasks/T013 (start, complete, cancel with a
// reason, swap; an archived truck or driver blocks Start) · P008 rules 5–11.
import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeftIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useParams } from "react-router";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { useShipment, useShipmentMutations } from "@/api/shipments.api";
import type { Shipment, ShipmentStatus } from "@/api/types";
import { Field, showApiError } from "@/components/form";
import {
  ArchivedBadge,
  ConfirmDialog,
  ErrorState,
  PageHeader,
  Plate,
  shipmentStatusLabel,
  StatusBadge,
} from "@/components/parts";
import { ShipmentFormDialog } from "@/components/ShipmentFormDialog";
import { Button } from "@/components/ui/button";
import { LiveReadingPanel } from "@/components/LiveReadingPanel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { formatDateTime, formatTemp } from "@/lib/format";
import { cancelSchema } from "@/schemas/shipment.schema";

import { NotYetPage } from "./NotYetPage";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

export function ShipmentDetailPage() {
  const id = Number(useParams().shipmentId);
  if (!Number.isSafeInteger(id) || id < 1)
    return (
      <NotYetPage title="Shipment not found" backTo="/shipments" backLabel="Go to Shipments" />
    );
  return <ShipmentLoader key={id} id={id} />;
}

function ShipmentLoader({ id }: { id: number }) {
  const shipment = useShipment(id);

  if (shipment.isPending) {
    return (
      <div className="flex flex-col gap-4" aria-busy="true">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }
  if (shipment.isError) {
    if (shipment.error instanceof ApiError && shipment.error.status === 404) {
      return (
        <NotYetPage title="Shipment not found" backTo="/shipments" backLabel="Go to Shipments" />
      );
    }
    return <ErrorState message="Couldn't load this shipment." onRetry={() => shipment.refetch()} />;
  }
  return <Detail s={shipment.data} onReload={() => void shipment.refetch()} />;
}

const FIELD_LABELS: Record<string, string> = {
  company_id: "company",
  truck_id: "truck",
  driver_id: "driver",
  origin: "from",
  destination: "to",
  temp_min_c: "minimum temperature",
  temp_max_c: "maximum temperature",
  planned_start: "planned start",
  planned_end: "planned end",
};

function Detail({ s, onReload }: { s: Shipment; onReload: () => void }) {
  const m = useShipmentMutations();
  const [editing, setEditing] = useState<"edit" | "swap" | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [confirming, setConfirming] = useState<"in_progress" | "completed" | null>(null);
  const archived = Boolean(s.truck_archived || s.driver_archived);
  const final = s.status === "completed" || s.status === "cancelled";

  const move = (target: ShipmentStatus, reason?: string) =>
    m.move.mutate(
      { id: s.id, version: s.version, to: target, reason },
      {
        onSuccess: (n) => {
          setConfirming(null);
          setCancelling(false);
          toast.dismiss(`plan-${n.id}`);
          toast.success(`${n.code} is now ${shipmentStatusLabel(n.status)}.`);
        },
        onError: (err) => {
          setConfirming(null);
          if (err instanceof ApiError && err.code === "EDIT_CONFLICT") {
            toast.error("Someone else changed this shipment. It has been reloaded.");
            onReload();
            return;
          }
          // Plan with fields missing (P008 rule 3): name them, and open Edit to fill them in.
          const missing = err instanceof ApiError ? Object.keys(err.fieldErrors()) : [];
          if (target === "planned" && missing.length > 0) {
            const names = missing.map((k) => FIELD_LABELS[k] ?? k).join(", ");
            toast.error(`To plan ${s.code}, fill in: ${names}.`, {
              id: `plan-${s.id}`,
              duration: Infinity,
            });
            setEditing("edit");
            return;
          }
          showApiError(err);
        },
      },
    );

  return (
    <>
      <Link
        to="/shipments"
        className="inline-flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeftIcon className="size-4" aria-hidden="true" /> Shipments
      </Link>
      <PageHeader
        documentTitle={`Shipment ${s.code}`}
        title={
          <span className="flex items-center gap-3">
            Shipment {s.code} <StatusBadge status={s.status} />
          </span>
        }
        action={
          final ? null : (
            <div className="flex flex-wrap items-center gap-2">
              {s.status === "draft" || s.status === "planned" ? (
                <Button onClick={() => setEditing("edit")}>Edit</Button>
              ) : null}
              {s.status === "in_progress" || (s.status === "planned" && archived) ? (
                <Button onClick={() => setEditing("swap")}>Swap truck or driver</Button>
              ) : null}
              {s.status === "planned" ? (
                <Button onClick={() => move("draft")}>Back to draft</Button>
              ) : null}
              <Button variant="destructive" onClick={() => setCancelling(true)}>
                Cancel shipment
              </Button>
              {s.status === "draft" ? (
                <Button variant="primary" onClick={() => move("planned")}>
                  Plan
                </Button>
              ) : null}
              {s.status === "planned" ? (
                <Button
                  variant="primary"
                  disabled={archived}
                  aria-describedby={archived ? "start-blocked" : undefined}
                  onClick={() => setConfirming("in_progress")}
                >
                  Start shipment
                </Button>
              ) : null}
              {s.status === "in_progress" ? (
                <Button variant="primary" onClick={() => setConfirming("completed")}>
                  Complete shipment
                </Button>
              ) : null}
            </div>
          )
        }
      >
        {final ? (
          <p className="text-xs text-muted-foreground">
            {shipmentStatusLabel(s.status)} shipments are read-only.
          </p>
        ) : null}
      </PageHeader>

      {archived && s.status === "planned" ? (
        <p
          id="start-blocked"
          role="status"
          className="rounded-md bg-warning-subtle p-4 text-sm text-warning"
        >
          This shipment's {s.truck_archived ? "truck" : "driver"} was deleted and is marked
          Archived. Swap it, or cancel the shipment, before starting it.
        </p>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Details</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Row label="Company">
              {s.company_id ? (
                <Link
                  to={`/companies/${s.company_id}/shipments`}
                  className="underline underline-offset-4"
                >
                  {s.company_name}
                </Link>
              ) : (
                "No company"
              )}
              {s.company_is_active === false ? (
                <span className="text-xs text-warning"> (Inactive)</span>
              ) : null}
            </Row>
            <Row label="Truck">
              <span className="flex items-center gap-2">
                <Plate value={s.truck_plate} />
                {s.truck_archived ? <ArchivedBadge /> : null}
              </span>
            </Row>
            <Row label="Driver">
              <span className="flex items-center gap-2">
                {s.driver_name ?? "—"}
                {s.driver_archived ? <ArchivedBadge /> : null}
              </span>
            </Row>
            <Row label="From">{s.origin || "—"}</Row>
            <Row label="To">{s.destination || "—"}</Row>
            <Row label="Temperature limits">
              {s.temp_min_c !== null && s.temp_max_c !== null
                ? `${formatTemp(s.temp_min_c)} to ${formatTemp(s.temp_max_c)}`
                : "—"}
            </Row>
            <Row label="Planned start">{formatDateTime(s.planned_start)}</Row>
            <Row label="Planned end">{formatDateTime(s.planned_end)}</Row>
            <Row label="Device">{s.truck_id ? (s.device_code ?? "No device installed") : "—"}</Row>
            {s.actual_start ? <Row label="Started">{formatDateTime(s.actual_start)}</Row> : null}
            {s.actual_end ? <Row label="Completed">{formatDateTime(s.actual_end)}</Row> : null}
          </dl>
        </CardContent>
      </Card>

      {/* tasks/T009: mounted only while In Progress, so leaving the page or a status change
          unmounts it and stops the 30-second polling. */}
      {s.status === "in_progress" ? <LiveReadingPanel shipmentId={s.id} /> : null}

      {s.status === "cancelled" ? (
        <Card tone="muted">
          <CardHeader>
            <CardTitle>Cancelled</CardTitle>
          </CardHeader>
          <dl className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Row label="By">{s.cancelled_by_name ?? "—"}</Row>
            <Row label="When">{formatDateTime(s.cancelled_at)}</Row>
            <Row label="Why">{s.cancel_reason ?? "—"}</Row>
          </dl>
        </Card>
      ) : null}

      {editing ? (
        <ShipmentFormDialog
          key={editing}
          shipment={s}
          swapOnly={editing === "swap"}
          onClose={() => setEditing(null)}
          onReload={onReload}
        />
      ) : null}

      {confirming ? (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setConfirming(null)}
          title={
            confirming === "in_progress"
              ? `Start shipment ${s.code}?`
              : `Complete shipment ${s.code}?`
          }
          description={
            confirming === "in_progress"
              ? "The real start time is saved now."
              : "The real end time is saved now and the shipment becomes read-only."
          }
          confirmLabel={confirming === "in_progress" ? "Start shipment" : "Complete shipment"}
          cancelLabel="Not now"
          tone="primary"
          busy={m.move.isPending}
          onConfirm={() => move(confirming)}
        />
      ) : null}

      {cancelling ? (
        <CancelDialog
          code={s.code}
          busy={m.move.isPending}
          onClose={() => setCancelling(false)}
          onCancel={(r) => move("cancelled", r)}
        />
      ) : null}
    </>
  );
}

function CancelDialog({
  code,
  busy,
  onClose,
  onCancel,
}: {
  code: string;
  busy: boolean;
  onClose: () => void;
  onCancel: (reason: string) => void;
}) {
  const form = useForm<{ reason: string }>({
    resolver: zodResolver(cancelSchema),
    defaultValues: { reason: "" },
  });
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={`Cancel shipment ${code}?`}
      description="Cancelled shipments are final. Say why; the reason, who cancelled and when are saved."
      confirmLabel="Cancel shipment"
      busy={busy}
      onConfirm={() => void form.handleSubmit((v) => onCancel(v.reason.trim()))()}
    >
      <Field
        id="cancel-reason"
        label="Reason"
        required
        error={form.formState.errors.reason?.message}
      >
        <Textarea maxLength={200} {...form.register("reason")} />
      </Field>
    </ConfirmDialog>
  );
}
