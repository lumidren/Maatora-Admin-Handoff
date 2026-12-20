// tasks/T007 · P007: the devices installed in this company's trucks, with the full installation
// history. Installing takes an In stock device and keeps the same Device ID (P009 rule 2).
import { zodResolver } from "@hookform/resolvers/zod";
import { MoreHorizontalIcon, PlusIcon } from "lucide-react";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import {
  INSTALL_PAGE_SIZE,
  useInstallationMutations,
  useInstallations,
} from "@/api/installations.api";
import { useInStockDevices } from "@/api/stock.api";
import { useActiveTrucks } from "@/api/trucks.api";
import type { Installation } from "@/api/types";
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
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
import { formatDate } from "@/lib/format";
import {
  type InstallForm,
  installSchema,
  type RemoveForm,
  removeSchema,
} from "@/schemas/device.schema";

import { DeviceName, FaultDialog, type FaultTarget, today } from "./DeviceParts";
import { FormDatePicker } from "./DatePicker";
import { Field, showApiError } from "./form";
import { EmptyState, ErrorState, Pagination, Plate, SkeletonRows } from "./parts";

export function DevicesTab({ companyId }: { companyId: number }) {
  const [page, setPage] = useState(1);
  const list = useInstallations(companyId, page);
  const [installing, setInstalling] = useState(false);
  const [removing, setRemoving] = useState<Installation | null>(null);
  const [faulting, setFaulting] = useState<FaultTarget | null>(null);
  const activeTruckIds = new Set(
    (list.data?.items ?? []).filter((i) => i.end_reason === null).map((i) => i.truck_id),
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <p className="text-xs text-muted-foreground">
          One device per truck. Removing a device or reporting a fault ends its subscription.
        </p>
        <Button variant="primary" onClick={() => setInstalling(true)}>
          <PlusIcon aria-hidden="true" />
          Install device
        </Button>
      </div>

      {list.isError ? (
        <ErrorState message="Couldn't load the devices." onRetry={() => list.refetch()} />
      ) : list.data?.total === 0 ? (
        <EmptyState
          message="No devices installed yet. Install an In stock device in one of this company's trucks."
          action={
            <Button
              className="w-fit bg-background hover:bg-divider"
              onClick={() => setInstalling(true)}
            >
              Install device
            </Button>
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Device ID</TableHead>
                <TableHead>Model</TableHead>
                <TableHead>Truck</TableHead>
                <TableHead>Installed</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Purchased</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <SkeletonRows cols={7} rows={3} />
              ) : (
                list.data.items.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell>
                      <DeviceName code={i.device_code} serial={i.device_serial_number} />
                    </TableCell>
                    <TableCell>{i.device_model}</TableCell>
                    <TableCell>
                      <Plate value={i.truck_plate} />
                    </TableCell>
                    <TableCell>
                      {formatDate(i.installed_on)}
                      <span className="block max-w-48 text-xs whitespace-normal text-muted-foreground">
                        by {i.installer_name}, {i.installer_phone}
                      </span>
                    </TableCell>
                    <TableCell>
                      {i.end_reason === null ? (
                        <Badge variant="success">Installed</Badge>
                      ) : (
                        <>
                          <Badge variant={i.end_reason === "fault" ? "destructive" : "neutral"}>
                            {i.end_reason === "fault" ? "Fault" : "Removed"}
                          </Badge>
                          <span className="block max-w-48 text-xs whitespace-normal text-muted-foreground">
                            {formatDate(i.removed_on)}
                            {i.removed_by_name
                              ? ` by ${[i.removed_by_name, i.removed_by_phone].filter(Boolean).join(", ")}`
                              : ""}
                          </span>
                        </>
                      )}
                    </TableCell>
                    <TableCell>
                      {formatDate(i.purchased_on)}
                      <span className="block text-xs text-muted-foreground tabular-nums">
                        Batch of {i.purchase_quantity}
                      </span>
                    </TableCell>
                    <TableCell className="w-12 text-right">
                      {i.end_reason === null ? (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              size="icon"
                              variant="ghost"
                              aria-label={`More actions for device ${i.device_code}`}
                            >
                              <MoreHorizontalIcon />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent>
                            <DropdownMenuItem onSelect={() => setRemoving(i)}>
                              Remove from truck
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              tone="destructive"
                              onSelect={() =>
                                setFaulting({
                                  id: i.device_id,
                                  code: i.device_code,
                                  installed: { companyId, truckPlate: i.truck_plate },
                                })
                              }
                            >
                              Report fault
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      ) : null}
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

      {installing ? (
        <InstallDialog
          companyId={companyId}
          busyTruckIds={activeTruckIds}
          onClose={() => setInstalling(false)}
        />
      ) : null}
      {removing ? (
        <RemoveDialog
          companyId={companyId}
          installation={removing}
          onClose={() => setRemoving(null)}
        />
      ) : null}
      {faulting ? <FaultDialog target={faulting} onClose={() => setFaulting(null)} /> : null}
    </div>
  );
}

function InstallDialog({
  companyId,
  busyTruckIds,
  onClose,
}: {
  companyId: number;
  busyTruckIds: Set<number>;
  onClose: () => void;
}) {
  const m = useInstallationMutations(companyId);
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const devices = useInStockDevices(search, true);
  const trucks = useActiveTrucks(companyId);
  const [conflict, setConflict] = useState<string | null>(null);
  const form = useForm<InstallForm>({
    resolver: zodResolver(installSchema),
    defaultValues: {
      device_id: "",
      truck_id: "",
      installer_name: "",
      installer_phone: "+20 ",
      installed_on: today(),
    },
  });
  const e = form.formState.errors;

  const submit = form.handleSubmit((v) => {
    setConflict(null);
    m.install.mutate(
      {
        deviceId: Number(v.device_id),
        truck_id: Number(v.truck_id),
        installer_name: v.installer_name,
        installer_phone: v.installer_phone,
        installed_on: v.installed_on,
      },
      {
        onSuccess: (i) => {
          toast.success(`${i.device_code} installed. Its monthly subscription has started.`);
          onClose();
        },
        onError: (err) => {
          // P007 AC #2: a device in another truck, or a truck that already has a device.
          if (
            err instanceof ApiError &&
            (err.code === "DEVICE_INSTALLED" || err.code === "INVALID_TRANSITION")
          ) {
            setConflict(err.message);
            void devices.refetch();
          } else showApiError(err, form.setError);
        },
      },
    );
  });

  const deviceItems = devices.data?.items ?? [];
  const truckItems = trucks.data?.items ?? [];

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Install device</DialogTitle>
          <DialogDescription>
            Pick an In stock device and one of this company's trucks. The device keeps its Device
            ID, and a monthly subscription starts.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="flex flex-col gap-2 lg:col-span-2">
            <div className="flex items-center gap-2">
              <Input
                aria-label="Search In stock devices by Device ID, serial number or model"
                placeholder="Search In stock devices"
                maxLength={100}
                value={typed}
                onChange={(ev) => setTyped(ev.target.value)}
                onKeyDown={(ev) => {
                  if (ev.key === "Enter") {
                    ev.preventDefault();
                    setSearch(typed.trim());
                  }
                }}
              />
              <Button onClick={() => setSearch(typed.trim())}>Search</Button>
            </div>
            <Field
              id="install-device"
              label="Device"
              required
              error={e.device_id?.message}
              hint={
                devices.isPending
                  ? "Loading In stock devices…"
                  : deviceItems.length === 0
                    ? "No In stock devices match. Register devices in Device stock first."
                    : `${devices.data?.total ?? 0} In stock${(devices.data?.total ?? 0) > deviceItems.length ? `; showing ${deviceItems.length}, search to narrow` : ""}.`
              }
            >
              <Controller
                control={form.control}
                name="device_id"
                render={({ field }) => (
                  <Select
                    value={field.value}
                    onValueChange={(v) => {
                      field.onChange(v);
                      form.clearErrors("device_id");
                    }}
                  >
                    <SelectTrigger
                      id="install-device"
                      aria-invalid={e.device_id ? true : undefined}
                    >
                      <SelectValue placeholder="Choose a device" />
                    </SelectTrigger>
                    <SelectContent>
                      {deviceItems.map((d) => (
                        <SelectItem key={d.id} value={String(d.id)}>
                          {d.code} · {d.model} · SN {d.serial_number}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              />
            </Field>
          </div>
          <div className="lg:col-span-2">
            <Field
              id="install-truck"
              label="Truck"
              required
              error={e.truck_id?.message}
              hint={
                truckItems.length === 0 && !trucks.isPending
                  ? "This company has no active trucks yet."
                  : undefined
              }
            >
              <Controller
                control={form.control}
                name="truck_id"
                render={({ field }) => (
                  <Select
                    value={field.value}
                    onValueChange={(v) => {
                      field.onChange(v);
                      form.clearErrors("truck_id");
                    }}
                  >
                    <SelectTrigger id="install-truck" aria-invalid={e.truck_id ? true : undefined}>
                      <SelectValue placeholder="Choose a truck" />
                    </SelectTrigger>
                    <SelectContent>
                      {truckItems.map((t) => (
                        <SelectItem
                          key={t.id}
                          value={String(t.id)}
                          disabled={busyTruckIds.has(t.id)}
                        >
                          <Plate value={t.plate} />
                          {t.model ? ` · ${t.model}` : ""}
                          {busyTruckIds.has(t.id) ? " · has a device" : ""}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              />
            </Field>
          </div>
          <Field
            id="install-by"
            label="Installed by"
            required
            error={e.installer_name?.message}
            hint="The person who fitted the device."
          >
            <Input maxLength={100} {...form.register("installer_name")} />
          </Field>
          <Field
            id="install-phone"
            label="Installer phone"
            required
            error={e.installer_phone?.message}
            hint="Include the country code, like +20 100 123 4567."
          >
            <Input type="tel" autoComplete="off" {...form.register("installer_phone")} />
          </Field>
          <Field id="install-on" label="Installation date" required error={e.installed_on?.message}>
            <FormDatePicker control={form.control} name="installed_on" max={today()} />
          </Field>
          {conflict ? (
            <p
              role="alert"
              className="rounded-md bg-warning-subtle p-4 text-sm text-warning lg:col-span-2"
            >
              {conflict}
            </p>
          ) : null}
          <DialogFooter className="lg:col-span-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={m.install.isPending}>
              Install device
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function RemoveDialog({
  companyId,
  installation,
  onClose,
}: {
  companyId: number;
  installation: Installation;
  onClose: () => void;
}) {
  const m = useInstallationMutations(companyId);
  const form = useForm<RemoveForm>({
    resolver: zodResolver(removeSchema),
    defaultValues: { removed_by_name: "", removed_by_phone: "+20 ", removed_on: today() },
  });
  const e = form.formState.errors;

  const submit = form.handleSubmit((v) =>
    m.remove.mutate(
      { deviceId: installation.device_id, ...v },
      {
        onSuccess: () => {
          toast.success(
            `${installation.device_code} removed and back In stock. Its subscription has ended.`,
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
    ),
  );

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Remove {installation.device_code} from truck</DialogTitle>
          <DialogDescription>
            The device goes back In stock, and its subscription for truck{" "}
            <Plate value={installation.truck_plate} /> ends on the removal date.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <Field
            id="remove-by"
            label="Removed by"
            required
            error={e.removed_by_name?.message}
            hint="The person who took the device out."
          >
            <Input maxLength={100} {...form.register("removed_by_name")} />
          </Field>
          <Field
            id="remove-phone"
            label="Phone"
            required
            error={e.removed_by_phone?.message}
            hint="Include the country code, like +20 100 123 4567."
          >
            <Input type="tel" autoComplete="off" {...form.register("removed_by_phone")} />
          </Field>
          <Field id="remove-on" label="Removal date" required error={e.removed_on?.message}>
            <FormDatePicker control={form.control} name="removed_on" max={today()} />
          </Field>
          <DialogFooter>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={m.remove.isPending}>
              Remove device
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
