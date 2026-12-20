// tasks/T011 · P006: a company's drivers. The backend checks and converts the phone to E.164
// (region EG); it is shown exactly as saved, like +201001234567 (P006 rule 6).
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { useDriverMutations, useDrivers } from "@/api/drivers.api";
import type { FleetQuery } from "@/api/fleet";
import type { Driver } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { type DriverForm, driverSchema } from "@/schemas/driver.schema";

import { changedFields, FleetTab } from "./FleetTab";
import { Field, showApiError } from "./form";
import { ConflictNotice } from "./parts";

export function DriversTab({ companyId }: { companyId: number }) {
  const [q, setQ] = useState<FleetQuery>({ search: "", show_archived: false, page: 1 });
  const [editing, setEditing] = useState<Driver | "new" | null>(null);
  const list = useDrivers(companyId, q);
  const m = useDriverMutations(companyId);

  return (
    <>
      <FleetTab<Driver>
        kind="drivers"
        words={{
          one: "driver",
          One: "Driver",
          empty: "No drivers yet.",
          search: "Search by name or phone",
        }}
        columns={[
          { head: "Full name", className: "font-medium", cell: (d) => d.full_name },
          {
            head: "Phone",
            className: "tabular-nums",
            cell: (d) => <bdi dir="ltr">{d.phone}</bdi>,
          },
        ]}
        name={(d) => d.full_name}
        label={(d) => `${d.full_name}${d.archived_at ? " (archived)" : ""}`}
        query={q}
        onQuery={setQ}
        list={list}
        archive={m.archive}
        restore={m.restore}
        onAdd={() => setEditing("new")}
        onEdit={setEditing}
      />
      {editing !== null ? (
        <DriverDialog
          key={editing === "new" ? "new" : `${editing.id}-${editing.version}`}
          companyId={companyId}
          driver={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onReload={async () => {
            if (editing === "new") return;
            const fresh = await list.refetch();
            setEditing(fresh.data?.items.find((d) => d.id === editing.id) ?? null);
          }}
        />
      ) : null}
    </>
  );
}

function DriverDialog({
  companyId,
  driver,
  onClose,
  onReload,
}: {
  companyId: number;
  driver: Driver | null;
  onClose: () => void;
  onReload: () => void;
}) {
  const m = useDriverMutations(companyId);
  const [conflict, setConflict] = useState(false);
  const form = useForm<DriverForm>({
    resolver: zodResolver(driverSchema),
    defaultValues: { full_name: driver?.full_name ?? "", phone: driver?.phone ?? "" },
  });
  const e = form.formState.errors;
  const busy = m.create.isPending || m.update.isPending;

  const onError = (err: unknown) => {
    if (err instanceof ApiError && err.code === "EDIT_CONFLICT") setConflict(true);
    else showApiError(err, form.setError, { ALREADY_EXISTS: "phone" });
  };

  const submit = form.handleSubmit((v) => {
    const input = { full_name: v.full_name.trim(), phone: v.phone.trim() };
    if (!driver) {
      m.create.mutate(input, {
        onSuccess: (d) => {
          toast.success(`${d.full_name} added.`);
          onClose();
        },
        onError,
      });
      return;
    }
    const patch = changedFields({ full_name: driver.full_name, phone: driver.phone }, input);
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    m.update.mutate(
      { id: driver.id, version: driver.version, ...patch },
      {
        onSuccess: () => {
          toast.success("Driver saved.");
          onClose();
        },
        onError,
      },
    );
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{driver ? `Edit driver ${driver.full_name}` : "Add driver"}</DialogTitle>
          <DialogDescription>
            A driver stays with this company; they can't be moved.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <Field id="driver-name" label="Full name" required error={e.full_name?.message}>
            <Input autoComplete="off" maxLength={60} {...form.register("full_name")} />
          </Field>
          <Field
            id="driver-phone"
            label="Phone"
            required
            error={e.phone?.message}
            hint="Without a country code, the number is read as Egyptian (+20)."
          >
            <Input type="tel" dir="ltr" autoComplete="off" {...form.register("phone")} />
          </Field>
          {conflict ? <ConflictNotice what="driver" onReload={onReload} /> : null}
          <DialogFooter>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={busy}>
              {driver ? "Save driver" : "Add driver"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
