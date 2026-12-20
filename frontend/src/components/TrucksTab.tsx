// tasks/T005 · P005: a company's trucks. Plates are saved normalised ("ط345") and always shown
// inside <bdi dir="rtl" lang="ar"> so Arabic letters and digits keep their order (P012).
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import type { FleetQuery } from "@/api/fleet";
import { useTruckMutations, useTrucks } from "@/api/trucks.api";
import type { Truck } from "@/api/types";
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
import { Textarea } from "@/components/ui/textarea";
import { formatPlate, isValidPlate, normalizePlate } from "@/schemas/plate";
import { type TruckForm, truckSchema } from "@/schemas/truck.schema";

import { changedFields, FleetTab } from "./FleetTab";
import { Field, showApiError } from "./form";
import { ConflictNotice, Plate } from "./parts";

export function TrucksTab({ companyId }: { companyId: number }) {
  const [q, setQ] = useState<FleetQuery>({ search: "", show_archived: false, page: 1 });
  const [editing, setEditing] = useState<Truck | "new" | null>(null);
  const list = useTrucks(companyId, q);
  const m = useTruckMutations(companyId);

  return (
    <>
      <FleetTab<Truck>
        kind="trucks"
        words={{
          one: "truck",
          One: "Truck",
          empty: "No trucks yet.",
          search: "Search by plate, model or note",
        }}
        columns={[
          {
            head: "Plate",
            className: "font-medium",
            cell: (t) => <Plate value={t.plate} />,
          },
          { head: "Model", cell: (t) => t.model ?? "—" },
          { head: "Note", className: "max-w-64 whitespace-normal", cell: (t) => t.note ?? "—" },
        ]}
        name={(t) => <Plate value={t.plate} />}
        label={(t) => `truck ${formatPlate(t.plate)}${t.archived_at ? " (archived)" : ""}`}
        query={q}
        onQuery={setQ}
        list={list}
        archive={m.archive}
        restore={m.restore}
        onAdd={() => setEditing("new")}
        onEdit={setEditing}
      />
      {editing !== null ? (
        <TruckDialog
          key={editing === "new" ? "new" : `${editing.id}-${editing.version}`}
          companyId={companyId}
          truck={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onReload={async () => {
            if (editing === "new") return;
            const fresh = await list.refetch();
            setEditing(fresh.data?.items.find((t) => t.id === editing.id) ?? null);
          }}
        />
      ) : null}
    </>
  );
}

const toInput = (v: { plate: string; model: string; note: string }) => ({
  plate: normalizePlate(v.plate),
  model: v.model.trim() || null,
  note: v.note.trim() || null,
});

function TruckDialog({
  companyId,
  truck,
  onClose,
  onReload,
}: {
  companyId: number;
  truck: Truck | null;
  onClose: () => void;
  onReload: () => void;
}) {
  const m = useTruckMutations(companyId);
  const [conflict, setConflict] = useState(false);
  const form = useForm<TruckForm>({
    resolver: zodResolver(truckSchema),
    defaultValues: {
      plate: truck ? formatPlate(truck.plate) : "",
      model: truck?.model ?? "",
      note: truck?.note ?? "",
    },
  });
  const e = form.formState.errors;
  const busy = m.create.isPending || m.update.isPending;

  const onError = (err: unknown) => {
    if (err instanceof ApiError && err.code === "EDIT_CONFLICT") setConflict(true);
    else showApiError(err, form.setError, { ALREADY_EXISTS: "plate" });
  };

  const submit = form.handleSubmit((v) => {
    const input = toInput(v);
    if (!truck) {
      m.create.mutate(input, {
        onSuccess: () => {
          toast.success("Truck added.");
          onClose();
        },
        onError,
      });
      return;
    }
    const patch = changedFields(
      { plate: truck.plate, model: truck.model, note: truck.note },
      input,
    );
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    m.update.mutate(
      { id: truck.id, version: truck.version, ...patch },
      {
        onSuccess: () => {
          toast.success("Truck saved.");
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
          <DialogTitle>
            {truck ? (
              <>
                Edit truck <Plate value={truck.plate} />
              </>
            ) : (
              "Add truck"
            )}
          </DialogTitle>
          <DialogDescription>A truck stays with this company; it can't be moved.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <Field
            id="truck-plate"
            label="Plate"
            required
            error={e.plate?.message}
            hint="1 to 3 Arabic letters and 1 to 4 digits, like ط 345. Spaces and Arabic digits are fine."
          >
            <Input
              dir="rtl"
              lang="ar"
              autoComplete="off"
              {...form.register("plate", {
                // Once typed, the plate is shown as on the truck: each letter apart (P005 rule 8).
                onBlur: (ev: React.FocusEvent<HTMLInputElement>) => {
                  if (isValidPlate(ev.target.value)) {
                    form.setValue("plate", formatPlate(ev.target.value));
                  }
                },
              })}
            />
          </Field>
          <Field id="truck-model" label="Model" error={e.model?.message} hint="Optional.">
            <Input maxLength={100} {...form.register("model")} />
          </Field>
          <Field id="truck-note" label="Note" error={e.note?.message} hint="Optional.">
            <Textarea maxLength={500} {...form.register("note")} />
          </Field>
          {conflict ? <ConflictNotice what="truck" onReload={onReload} /> : null}
          <DialogFooter>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={busy}>
              {truck ? "Save truck" : "Add truck"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
