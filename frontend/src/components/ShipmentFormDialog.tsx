// tasks/T012 (create and edit) and tasks/T013 (swap truck or driver while In Progress) · P008.
// "Save as planned" is the primary action; a Draft can be saved with no company at all.
import { zodResolver } from "@hookform/resolvers/zod";
import { type ReactNode, useState } from "react";
import { Controller, type Resolver, useForm, useWatch } from "react-hook-form";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { useAllCompanies } from "@/api/companies.api";
import { useActiveDrivers } from "@/api/drivers.api";
import { useShipmentMutations } from "@/api/shipments.api";
import { useActiveTrucks } from "@/api/trucks.api";
import type { Shipment, ShipmentInput } from "@/api/types";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { fromCairoInput, tempInput, toCairoInput } from "@/lib/format";
import { type ShipmentForm, shipmentSchema } from "@/schemas/shipment.schema";

import { FormDateTimePicker } from "./DatePicker";
import { Field, showApiError } from "./form";
import { ConflictNotice, Plate } from "./parts";

const str = (n: number | null | undefined) => (n === null || n === undefined ? "" : String(n));

function toForm(s: Shipment | null): ShipmentForm {
  return {
    intent: "planned",
    company_id: str(s?.company_id),
    truck_id: str(s?.truck_id),
    driver_id: str(s?.driver_id),
    origin: s?.origin ?? "",
    destination: s?.destination ?? "",
    temp_min_c: tempInput(s?.temp_min_c),
    temp_max_c: tempInput(s?.temp_max_c),
    planned_start: toCairoInput(s?.planned_start),
    planned_end: toCairoInput(s?.planned_end),
  };
}

/** Form values → API body. Temperatures stay strings ("5.5") so one decimal is kept exactly. */
function toInput(v: ShipmentForm): ShipmentInput {
  const id = (x: string) => (x === "" ? null : Number(x));
  const text = (x: string) => (x.trim() === "" ? null : x.trim());
  return {
    company_id: id(v.company_id),
    truck_id: id(v.truck_id),
    driver_id: id(v.driver_id),
    origin: text(v.origin),
    destination: text(v.destination),
    temp_min_c: text(v.temp_min_c),
    temp_max_c: text(v.temp_max_c),
    planned_start: fromCairoInput(v.planned_start),
    planned_end: fromCairoInput(v.planned_end),
  };
}

/** Only what changed, so an edit never re-sends (and re-checks) untouched fields. */
function changes(before: ShipmentInput, after: ShipmentInput): Partial<ShipmentInput> {
  const out: Partial<ShipmentInput> = {};
  for (const key of Object.keys(after) as (keyof ShipmentInput)[]) {
    const a = after[key];
    const b = before[key];
    const same =
      key === "temp_min_c" || key === "temp_max_c"
        ? (a === null ? null : Number(a)) === (b === null ? null : Number(b))
        : key === "planned_start" || key === "planned_end"
          ? (a === null ? null : Date.parse(String(a))) ===
            (b === null ? null : Date.parse(String(b)))
          : a === b;
    if (!same) (out as Record<string, unknown>)[key] = a;
  }
  return out;
}

/** Radix Select has no empty option, so "No company" uses a stand-in value. */
const NO_COMPANY = "none";

export function ShipmentFormDialog({
  shipment,
  swapOnly = false,
  onClose,
  onReload,
}: {
  shipment: Shipment | null;
  swapOnly?: boolean;
  onClose: () => void;
  /** Reloads the shipment after a 409 EDIT_CONFLICT (someone else saved first). */
  onReload?: () => void;
}) {
  const navigate = useNavigate();
  const m = useShipmentMutations();
  const companies = useAllCompanies(!swapOnly);
  const form = useForm<ShipmentForm>({
    resolver: zodResolver(shipmentSchema) as Resolver<ShipmentForm>,
    defaultValues: toForm(shipment),
  });
  const [inactiveWarning, setInactiveWarning] = useState(shipment?.company_is_active === false);
  const [conflict, setConflict] = useState(false);
  const companyId = useWatch({ control: form.control, name: "company_id" });
  const trucks = useActiveTrucks(companyId ? Number(companyId) : null);
  const drivers = useActiveDrivers(companyId ? Number(companyId) : null);
  const company = companies.data?.items.find((c) => String(c.id) === companyId);
  const e = form.formState.errors;
  const busy = m.create.isPending || m.update.isPending || m.move.isPending;
  const status = shipment?.status ?? "draft";

  const onError = (err: unknown) => {
    if (err instanceof ApiError && err.code === "EDIT_CONFLICT") {
      setConflict(true);
      return;
    }
    if (err instanceof ApiError && err.code === "ALREADY_BOOKED") {
      const field = err.fieldErrors().driver_id !== undefined ? "driver_id" : "truck_id";
      form.setError(field, { message: err.message });
      return;
    }
    showApiError(err, form.setError);
  };

  const done = (s: Shipment, verb: string) => {
    toast.dismiss(`plan-${s.id}`);
    toast.success(`${s.code} ${verb}.`);
    if (s.warning) toast.warning(s.warning, { duration: Infinity });
    else if (s.status === "draft" && s.company_is_active === false) {
      toast.warning(
        `${s.company_name} is Inactive, so ${s.code} can't become Planned until it's Active.`,
        { duration: Infinity },
      );
    }
    onClose();
    navigate(`/shipments/${s.id}`);
  };

  const save = (intent: "draft" | "planned") => {
    form.setValue("intent", intent);
    if (intent === "planned" && company && !company.is_active) {
      form.setError("company_id", {
        message: "This company is Inactive. Make it Active before planning, or save as draft.",
      });
      return;
    }
    void form.handleSubmit((v) => {
      const input = toInput(v);
      if (!shipment) {
        m.create.mutate(
          { ...input, status: intent },
          {
            onSuccess: (s) => done(s, intent === "planned" ? "planned" : "saved as draft"),
            onError,
          },
        );
        return;
      }
      const changed = changes(toInput(toForm(shipment)), input);
      const patch = swapOnly
        ? Object.fromEntries(
            Object.entries(changed).filter(([k]) => k === "truck_id" || k === "driver_id"),
          )
        : changed;
      const afterSave = (s: Shipment) => {
        if (!swapOnly && intent === "planned" && s.status === "draft") {
          m.move.mutate(
            { id: s.id, version: s.version, to: "planned" },
            { onSuccess: (p) => done(p, "planned"), onError },
          );
        } else done(s, swapOnly ? "updated" : "saved");
      };
      if (Object.keys(patch).length === 0) {
        if (!swapOnly && intent === "planned" && shipment.status === "draft") afterSave(shipment);
        else onClose();
        return;
      }
      m.update.mutate(
        { id: shipment.id, version: shipment.version, ...patch },
        { onSuccess: afterSave, onError },
      );
    })();
  };

  // The shipment's own truck or driver may be archived (tasks/T013), so it isn't in the active
  // list; keep it as an option so the Select still shows what is on the shipment.
  const truckOptions = (trucks.data?.items ?? []).map((t) => ({
    value: String(t.id),
    label: <Plate value={t.plate} />,
  }));
  if (
    shipment?.truck_id &&
    String(shipment.company_id) === companyId &&
    !truckOptions.some((o) => o.value === String(shipment.truck_id))
  ) {
    truckOptions.unshift({
      value: String(shipment.truck_id),
      label: (
        <>
          <Plate value={shipment.truck_plate} /> {shipment.truck_archived ? "(Archived)" : ""}
        </>
      ),
    });
  }
  const driverOptions: { value: string; label: ReactNode }[] = (drivers.data?.items ?? []).map(
    (d) => ({ value: String(d.id), label: d.full_name }),
  );
  if (
    shipment?.driver_id &&
    String(shipment.company_id) === companyId &&
    !driverOptions.some((o) => o.value === String(shipment.driver_id))
  ) {
    driverOptions.unshift({
      value: String(shipment.driver_id),
      label: shipment.driver_archived ? `${shipment.driver_name} (Archived)` : shipment.driver_name,
    });
  }
  // In swap mode the company list isn't loaded; show the shipment's company only.
  const companyOptions = swapOnly
    ? [{ value: str(shipment?.company_id), label: shipment?.company_name ?? "" }]
    : (companies.data?.items ?? []).map((c) => ({
        value: String(c.id),
        label: c.is_active ? c.name : `${c.name} (Inactive)`,
      }));

  const select = (
    name: "company_id" | "truck_id" | "driver_id",
    placeholder: string,
    options: { value: string; label: ReactNode }[],
    disabled = false,
  ) => (
    <Controller
      control={form.control}
      name={name}
      render={({ field }) => (
        <Select
          value={field.value}
          disabled={disabled}
          onValueChange={(picked) => {
            const v = picked === NO_COMPANY ? "" : picked;
            field.onChange(v);
            form.clearErrors(name);
            if (name === "company_id") {
              form.setValue("truck_id", "");
              form.setValue("driver_id", "");
              setInactiveWarning(
                companies.data?.items.find((c) => String(c.id) === v)?.is_active === false,
              );
            }
          }}
        >
          <SelectTrigger id={`shipment-${name}`} aria-invalid={e[name] ? true : undefined}>
            <SelectValue placeholder={placeholder} />
          </SelectTrigger>
          <SelectContent>
            {name === "company_id" && !swapOnly ? (
              <SelectItem value={NO_COMPANY}>No company</SelectItem>
            ) : null}
            {options.map((o) => (
              <SelectItem key={o.value} value={o.value}>
                {o.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
    />
  );

  const noCompany = !companyId;
  // A company with no active trucks or drivers would open an empty list with no word why.
  const noTrucks = !noCompany && trucks.isSuccess && truckOptions.length === 0;
  const noDrivers = !noCompany && drivers.isSuccess && driverOptions.length === 0;
  const title = !shipment
    ? "Create shipment"
    : swapOnly
      ? `Swap truck or driver on ${shipment.code}`
      : `Edit ${shipment.code}`;

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {swapOnly
              ? "Only the truck and driver change here; everything else stays as it is."
              : "Times are Cairo time. A draft can be saved with fields left empty."}
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="grid grid-cols-1 gap-4 lg:grid-cols-2"
          onSubmit={(ev) => {
            ev.preventDefault();
            save("planned");
          }}
        >
          <div className="lg:col-span-2">
            <Field id="shipment-company_id" label="Company" error={e.company_id?.message}>
              {select("company_id", "No company", companyOptions, swapOnly)}
            </Field>
            {inactiveWarning && !e.company_id ? (
              <p className="pt-2 text-xs text-warning">
                This company is Inactive: the shipment can be saved as a draft but can't become
                Planned.
              </p>
            ) : null}
          </div>
          <Field
            id="shipment-truck_id"
            label="Truck"
            error={e.truck_id?.message}
            hint={
              noCompany
                ? "Choose a company first."
                : noTrucks
                  ? "This company has no active trucks yet."
                  : undefined
            }
          >
            {select("truck_id", "Choose a truck", truckOptions, noCompany || noTrucks)}
          </Field>
          <Field
            id="shipment-driver_id"
            label="Driver"
            error={e.driver_id?.message}
            hint={
              noCompany
                ? "Choose a company first."
                : noDrivers
                  ? "This company has no active drivers yet."
                  : undefined
            }
          >
            {select("driver_id", "Choose a driver", driverOptions, noCompany || noDrivers)}
          </Field>
          {swapOnly ? null : (
            <>
              <Field id="shipment-origin" label="From" error={e.origin?.message}>
                <Input {...form.register("origin")} />
              </Field>
              <Field id="shipment-destination" label="To" error={e.destination?.message}>
                <Input {...form.register("destination")} />
              </Field>
              <Field
                id="shipment-min"
                label="Minimum temperature (°C)"
                error={e.temp_min_c?.message}
              >
                <Input inputMode="decimal" {...form.register("temp_min_c")} />
              </Field>
              <Field
                id="shipment-max"
                label="Maximum temperature (°C)"
                error={e.temp_max_c?.message}
              >
                <Input inputMode="decimal" {...form.register("temp_max_c")} />
              </Field>
              <Field id="shipment-start" label="Planned start" error={e.planned_start?.message}>
                <FormDateTimePicker
                  control={form.control}
                  name="planned_start"
                  timeLabel="Planned start time, 24-hour"
                />
              </Field>
              <Field id="shipment-end" label="Planned end" error={e.planned_end?.message}>
                <FormDateTimePicker
                  control={form.control}
                  name="planned_end"
                  timeLabel="Planned end time, 24-hour"
                />
              </Field>
            </>
          )}
          {conflict ? (
            <div className="lg:col-span-2">
              <ConflictNotice
                what="shipment"
                onReload={() => {
                  onClose();
                  onReload?.();
                }}
              />
            </div>
          ) : null}
          <DialogFooter className="lg:col-span-2">
            <Button onClick={onClose}>Cancel</Button>
            {swapOnly ? (
              <Button type="submit" variant="primary" disabled={busy}>
                Save swap
              </Button>
            ) : status === "planned" ? (
              <Button type="submit" variant="primary" disabled={busy}>
                Save
              </Button>
            ) : (
              <>
                <Button disabled={busy} onClick={() => save("draft")}>
                  Save as draft
                </Button>
                <Button type="submit" variant="primary" disabled={busy}>
                  Save as planned
                </Button>
              </>
            )}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
