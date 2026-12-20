// Pieces shared by Device stock (tasks/T006) and a company's Devices tab (tasks/T007).
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { useDeviceMutations } from "@/api/stock.api";
import type { DeviceStatus } from "@/api/types";
import { Badge } from "@/components/ui/badge";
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
import { cairoDateKey } from "@/lib/format";
import { type ReportFaultForm, reportFaultSchema } from "@/schemas/device.schema";

import { FormDatePicker } from "./DatePicker";
import { Field, showApiError } from "./form";
import { Plate } from "./parts";

const DEVICE: Record<
  DeviceStatus,
  { label: string; variant: "neutral" | "success" | "warning" | "destructive" }
> = {
  in_stock: { label: "In stock", variant: "neutral" },
  installed: { label: "Installed", variant: "success" },
  fault: { label: "Fault", variant: "destructive" },
  archived: { label: "Archived", variant: "warning" },
};

export function DeviceStatusBadge({ status }: { status: DeviceStatus }) {
  const s = DEVICE[status];
  return <Badge variant={s.variant}>{s.label}</Badge>;
}

/** The Device ID with its serial number underneath (P007, P009). */
export function DeviceName({ code, serial }: { code: string; serial: string }) {
  return (
    <>
      <span className="font-medium">{code}</span>
      <span className="block text-xs text-muted-foreground">SN {serial}</span>
    </>
  );
}

export const today = () => cairoDateKey(new Date());

export interface FaultTarget {
  id: number;
  code: string;
  /** Set when the device is in a truck: who took it out is then required too. */
  installed?: { companyId: number; truckPlate: string | null };
}

/**
 * "Mark fault" (in stock) or "Report fault" (installed). For an installed device the server ends
 * the installation and its subscription and opens an alert for that company (P007 rule 7, P014).
 */
export function FaultDialog({ target, onClose }: { target: FaultTarget; onClose: () => void }) {
  const m = useDeviceMutations();
  const installed = target.installed;
  const form = useForm<ReportFaultForm>({
    // In stock there's no remover, so those two fields are filled with placeholders the schema
    // accepts and are never sent.
    resolver: zodResolver(reportFaultSchema),
    defaultValues: {
      removed_by_name: installed ? "" : "-",
      removed_by_phone: installed ? "+20 " : "00000000",
      fault_on: today(),
      fault_note: "",
    },
  });
  const e = form.formState.errors;

  const submit = form.handleSubmit((v) => {
    m.markFault.mutate(
      {
        id: target.id,
        fault_on: v.fault_on,
        fault_note: v.fault_note,
        ...(installed
          ? {
              company_id: installed.companyId,
              removed_by_name: v.removed_by_name,
              removed_by_phone: v.removed_by_phone,
            }
          : {}),
      },
      {
        onSuccess: () => {
          toast.success(
            installed
              ? `${target.code} reported as Fault. Its installation and subscription have ended.`
              : `${target.code} marked as Fault.`,
          );
          onClose();
        },
        onError: (err) => {
          if (err instanceof ApiError && err.code === "EDIT_CONFLICT") {
            onClose();
            showApiError(err);
          } else showApiError(err, form.setError);
        },
      },
    );
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {installed ? "Report fault" : "Mark fault"}: {target.code}
          </DialogTitle>
          <DialogDescription>
            {installed ? (
              <>
                The device comes out of truck <Plate value={installed.truckPlate} />, its
                subscription ends, and an alert opens for this company. It keeps its Device ID and
                moves to Fault devices.
              </>
            ) : (
              "The device moves to Fault devices until it's repaired."
            )}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          {installed ? (
            <>
              <Field
                id="fault-by"
                label="Removed by"
                required
                error={e.removed_by_name?.message}
                hint="The person who took the device out of the truck."
              >
                <Input maxLength={100} {...form.register("removed_by_name")} />
              </Field>
              <Field
                id="fault-phone"
                label="Phone"
                required
                error={e.removed_by_phone?.message}
                hint="Include the country code, like +20 100 123 4567."
              >
                <Input type="tel" autoComplete="off" {...form.register("removed_by_phone")} />
              </Field>
            </>
          ) : null}
          <Field id="fault-on" label="Fault date" required error={e.fault_on?.message}>
            <FormDatePicker control={form.control} name="fault_on" max={today()} />
          </Field>
          <Field id="fault-note" label="What's wrong" required error={e.fault_note?.message}>
            <Textarea maxLength={500} {...form.register("fault_note")} />
          </Field>
          <DialogFooter>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="destructive" disabled={m.markFault.isPending}>
              {installed ? "Report fault" : "Mark fault"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
