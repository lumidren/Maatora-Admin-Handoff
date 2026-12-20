// tasks/T006 · P009: Device stock, the one source of truth for every monitoring unit. Three tabs:
// All devices, Fault devices and Purchase history. Devices are archived, never deleted.
import { zodResolver } from "@hookform/resolvers/zod";
import { FileTextIcon, MoreHorizontalIcon, PlusIcon, SearchIcon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { api, ApiError } from "@/api/client";
import {
  type DeviceQuery,
  receiptUrl,
  STOCK_PAGE_SIZE,
  useDeviceMutations,
  useDevices,
  usePurchaseMutations,
  usePurchases,
} from "@/api/stock.api";
import type { Device, Purchase } from "@/api/types";
import {
  DeviceName,
  DeviceStatusBadge,
  FaultDialog,
  type FaultTarget,
  today,
} from "@/components/DeviceParts";
import { FormDatePicker } from "@/components/DatePicker";
import { Field, showApiError } from "@/components/form";
import {
  ConfirmDialog,
  ConflictNotice,
  EmptyState,
  ErrorState,
  PageHeader,
  Pagination,
  Plate,
  SkeletonRows,
} from "@/components/parts";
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
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatDate, formatMoney } from "@/lib/format";
import {
  type PurchaseForm,
  purchaseSchema,
  type RegisterDeviceForm,
  registerDeviceSchema,
} from "@/schemas/device.schema";

const TABS = ["devices", "fault", "purchases"] as const;
type Tab = (typeof TABS)[number];

export function DeviceStockPage() {
  const [params, setParams] = useSearchParams();
  const tab: Tab = TABS.includes(params.get("tab") as Tab) ? (params.get("tab") as Tab) : "devices";
  const [recording, setRecording] = useState(false);

  return (
    <>
      <PageHeader
        title="Device stock"
        action={
          <Button variant="primary" onClick={() => setRecording(true)}>
            <PlusIcon aria-hidden="true" />
            Record purchase
          </Button>
        }
      >
        <p className="text-xs text-muted-foreground">
          Every monitoring unit we own. An installed device keeps the same Device ID.
        </p>
      </PageHeader>
      <Tabs
        value={tab}
        onValueChange={(t) => setParams(t === "devices" ? {} : { tab: t }, { replace: true })}
      >
        <TabsList aria-label="Device stock sections">
          <TabsTrigger value="devices">All devices</TabsTrigger>
          <TabsTrigger value="fault">Fault devices</TabsTrigger>
          <TabsTrigger value="purchases">Purchase history</TabsTrigger>
        </TabsList>
        <TabsContent value="devices">
          <DevicesList
            key={`${params.get("search") ?? ""}|${params.get("show_archived") ?? ""}`}
            initialSearch={params.get("search") ?? ""}
            initialArchived={params.get("show_archived") === "true"}
          />
        </TabsContent>
        <TabsContent value="fault">
          <FaultList />
        </TabsContent>
        <TabsContent value="purchases">
          <PurchasesList onRecord={() => setRecording(true)} />
        </TabsContent>
      </Tabs>
      {recording ? <PurchaseDialog purchase={null} onClose={() => setRecording(false)} /> : null}
    </>
  );
}

const STATUS_OPTIONS: { value: DeviceQuery["status"]; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "in_stock", label: "In stock" },
  { value: "installed", label: "Installed" },
  { value: "fault", label: "Fault" },
];

/** The row actions and their dialogs, shared by the All devices and Fault devices tabs. */
function useDeviceActions() {
  const m = useDeviceMutations();
  const [editing, setEditing] = useState<Device | null>(null);
  const [faulting, setFaulting] = useState<FaultTarget | null>(null);
  const [archiving, setArchiving] = useState<Device | null>(null);

  const repaired = (d: Device) =>
    m.markRepaired.mutate(d.id, {
      onSuccess: () => toast.success(`${d.code} repaired and back in stock.`),
      onError: (err) => showApiError(err),
    });
  const restore = (d: Device) =>
    m.restore.mutate(d.id, {
      onSuccess: () => toast.success(`${d.code} restored to In stock.`),
      onError: (err) => showApiError(err),
    });

  const menu = (d: Device) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="icon" variant="ghost" aria-label={`More actions for device ${d.code}`}>
          <MoreHorizontalIcon />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        {d.status === "archived" ? (
          <DropdownMenuItem onSelect={() => restore(d)}>Restore</DropdownMenuItem>
        ) : (
          <>
            <DropdownMenuItem onSelect={() => setEditing(d)}>Edit</DropdownMenuItem>
            {d.status === "in_stock" || d.status === "installed" ? (
              <DropdownMenuItem
                tone="destructive"
                onSelect={() =>
                  setFaulting({
                    id: d.id,
                    code: d.code,
                    installed:
                      d.status === "installed" && d.company_id
                        ? { companyId: d.company_id, truckPlate: d.truck_plate ?? null }
                        : undefined,
                  })
                }
              >
                {d.status === "installed" ? "Report fault" : "Mark fault"}
              </DropdownMenuItem>
            ) : null}
            {d.status === "fault" ? (
              <DropdownMenuItem onSelect={() => repaired(d)}>Mark repaired</DropdownMenuItem>
            ) : null}
            {d.status === "in_stock" || d.status === "fault" ? (
              <DropdownMenuItem tone="destructive" onSelect={() => setArchiving(d)}>
                Archive
              </DropdownMenuItem>
            ) : null}
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const dialogs = (
    <>
      {editing ? (
        <EditDeviceDialog
          key={`${editing.id}-${editing.version}`}
          device={editing}
          onClose={() => setEditing(null)}
          onReload={(fresh) => setEditing(fresh)}
        />
      ) : null}
      {faulting ? <FaultDialog target={faulting} onClose={() => setFaulting(null)} /> : null}
      {archiving ? (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setArchiving(null)}
          title={`Archive device ${archiving.code}?`}
          description={`It's hidden from stock but kept for history. You can restore it from "Show archived".`}
          confirmLabel="Archive device"
          busy={m.archive.isPending}
          onConfirm={() =>
            m.archive.mutate(archiving.id, {
              onSuccess: () => {
                toast.success(`${archiving.code} archived.`);
                setArchiving(null);
              },
              onError: (err) => {
                setArchiving(null);
                showApiError(err);
              },
            })
          }
        />
      ) : null}
    </>
  );
  return { menu, dialogs };
}

function SearchBox({
  label,
  value,
  onSearch,
}: {
  label: string;
  value: string;
  onSearch: (s: string) => void;
}) {
  const [typed, setTyped] = useState(value);
  return (
    <form
      role="search"
      className="flex min-w-48 flex-1 items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(typed.trim());
      }}
    >
      <Input
        aria-label={label}
        placeholder={label}
        maxLength={100}
        value={typed}
        onChange={(e) => setTyped(e.target.value)}
      />
      <Button type="submit" aria-label="Search">
        <SearchIcon aria-hidden="true" />
      </Button>
      {value ? (
        <Button
          onClick={() => {
            setTyped("");
            onSearch("");
          }}
        >
          Clear
        </Button>
      ) : null}
    </form>
  );
}

function DevicesList({
  initialSearch,
  initialArchived,
}: {
  initialSearch: string;
  initialArchived: boolean;
}) {
  const [q, setQ] = useState<DeviceQuery>({
    search: initialSearch,
    status: "all",
    show_archived: initialArchived,
    page: 1,
  });
  const list = useDevices(q);
  const actions = useDeviceActions();

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <SearchBox
          label="Search by Device ID, serial number or model"
          value={q.search}
          onSearch={(search) => setQ({ ...q, search, page: 1 })}
        />
        <Select
          value={q.status}
          onValueChange={(v) => setQ({ ...q, status: v as DeviceQuery["status"], page: 1 })}
        >
          <SelectTrigger className="w-44" aria-label="Status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {STATUS_OPTIONS.map((s) => (
              <SelectItem key={s.value} value={s.value}>
                {s.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="flex items-center gap-2">
          <Switch
            id="devices-archived"
            checked={q.show_archived}
            onCheckedChange={(v) => setQ({ ...q, show_archived: v, page: 1 })}
          />
          <Label htmlFor="devices-archived">Show archived</Label>
        </div>
      </div>

      {list.isError ? (
        <ErrorState message="Couldn't load the devices." onRetry={() => list.refetch()} />
      ) : list.data?.total === 0 ? (
        <EmptyState
          message={
            q.search || q.status !== "all"
              ? "No devices match your filters."
              : "No devices yet. Record a purchase, then register its devices from Purchase history."
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Device ID</TableHead>
                <TableHead>Model</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Installed in</TableHead>
                <TableHead>Purchased</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <SkeletonRows cols={6} />
              ) : (
                list.data.items.map((d) => (
                  <TableRow key={d.id}>
                    <TableCell>
                      <DeviceName code={d.code} serial={d.serial_number} />
                    </TableCell>
                    <TableCell>{d.model}</TableCell>
                    <TableCell>
                      <DeviceStatusBadge status={d.status} />
                    </TableCell>
                    <TableCell>
                      {d.status === "installed" ? (
                        <>
                          {d.company_name ?? "—"}
                          <span className="block text-xs text-muted-foreground">
                            Truck <Plate value={d.truck_plate} />
                          </span>
                        </>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </TableCell>
                    <TableCell>
                      {formatDate(d.purchased_on)}
                      <span className="block text-xs text-muted-foreground tabular-nums">
                        Batch of {d.purchase_quantity}
                      </span>
                    </TableCell>
                    <TableCell className="w-12 text-right">{actions.menu(d)}</TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {list.data ? (
            <Pagination
              page={q.page}
              pageSize={STOCK_PAGE_SIZE}
              total={list.data.total}
              onPage={(page) => setQ({ ...q, page })}
            />
          ) : null}
        </>
      )}
      {actions.dialogs}
    </div>
  );
}

function FaultList() {
  const [page, setPage] = useState(1);
  const list = useDevices({ search: "", status: "fault", show_archived: false, page });
  const actions = useDeviceActions();
  return (
    <div className="flex flex-col gap-4">
      {list.isError ? (
        <ErrorState message="Couldn't load the Fault devices." onRetry={() => list.refetch()} />
      ) : list.data?.total === 0 ? (
        <EmptyState message="No Fault devices. Devices marked Fault appear here until they're repaired or archived." />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Device ID</TableHead>
                <TableHead>Model</TableHead>
                <TableHead>Fault date</TableHead>
                <TableHead>What's wrong</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <SkeletonRows cols={5} rows={3} />
              ) : (
                list.data.items.map((d) => (
                  <TableRow key={d.id}>
                    <TableCell>
                      <DeviceName code={d.code} serial={d.serial_number} />
                    </TableCell>
                    <TableCell>{d.model}</TableCell>
                    <TableCell>{formatDate(d.fault_on)}</TableCell>
                    <TableCell className="max-w-80 whitespace-normal">
                      {d.fault_note ?? "—"}
                    </TableCell>
                    <TableCell className="w-12 text-right">{actions.menu(d)}</TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {list.data ? (
            <Pagination
              page={page}
              pageSize={STOCK_PAGE_SIZE}
              total={list.data.total}
              onPage={setPage}
            />
          ) : null}
        </>
      )}
      {actions.dialogs}
    </div>
  );
}

function PurchasesList({ onRecord }: { onRecord: () => void }) {
  const [page, setPage] = useState(1);
  const list = usePurchases(page);
  const [editing, setEditing] = useState<Purchase | null>(null);
  const [registering, setRegistering] = useState<Purchase | null>(null);

  return (
    <div className="flex flex-col gap-4">
      {list.isError ? (
        <ErrorState message="Couldn't load the purchases." onRetry={() => list.refetch()} />
      ) : list.data?.total === 0 ? (
        <EmptyState
          message="No purchases yet."
          action={
            <Button className="w-fit bg-background hover:bg-divider" onClick={onRecord}>
              Record purchase
            </Button>
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Purchased</TableHead>
                <TableHead>Model</TableHead>
                <TableHead className="text-right">Registered</TableHead>
                <TableHead>Bought by</TableHead>
                <TableHead>Received by</TableHead>
                <TableHead>Supplier</TableHead>
                <TableHead className="text-right">Total cost</TableHead>
                <TableHead>Receipt</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <SkeletonRows cols={9} rows={3} />
              ) : (
                list.data.items.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell>{formatDate(p.purchased_on)}</TableCell>
                    <TableCell className="font-medium">{p.model}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {p.registered_count} / {p.quantity}
                    </TableCell>
                    <TableCell className="whitespace-normal">{p.bought_by}</TableCell>
                    <TableCell className="whitespace-normal">{p.received_by}</TableCell>
                    <TableCell className="whitespace-normal">{p.supplier ?? "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatMoney(p.total_cost)}
                    </TableCell>
                    <TableCell>
                      {p.receipt_file_id ? (
                        <a
                          href={receiptUrl(p.id)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 underline underline-offset-4"
                        >
                          <FileTextIcon className="size-4" aria-hidden="true" />
                          Open PDF
                          <span className="sr-only">
                            {" "}
                            receipt for the {formatDate(p.purchased_on)} purchase (opens in a new
                            tab)
                          </span>
                        </a>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </TableCell>
                    <TableCell className="w-12 text-right">
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            size="icon"
                            variant="ghost"
                            aria-label={`More actions for the ${p.model} purchase of ${formatDate(p.purchased_on)}`}
                          >
                            <MoreHorizontalIcon />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent>
                          {p.registered_count < p.quantity ? (
                            <DropdownMenuItem onSelect={() => setRegistering(p)}>
                              Register device
                            </DropdownMenuItem>
                          ) : null}
                          <DropdownMenuItem onSelect={() => setEditing(p)}>Edit</DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {list.data ? (
            <Pagination
              page={page}
              pageSize={STOCK_PAGE_SIZE}
              total={list.data.total}
              onPage={setPage}
            />
          ) : null}
        </>
      )}
      {editing ? (
        <PurchaseDialog
          key={`${editing.id}-${editing.version}`}
          purchase={editing}
          onClose={() => setEditing(null)}
          onReload={async () => {
            const fresh = await list.refetch();
            setEditing(fresh.data?.items.find((p) => p.id === editing.id) ?? null);
          }}
        />
      ) : null}
      {registering ? (
        <RegisterDeviceDialog purchase={registering} onClose={() => setRegistering(null)} />
      ) : null}
    </div>
  );
}

function toPurchaseForm(p: Purchase | null): PurchaseForm {
  return {
    purchased_on: p?.purchased_on ?? today(),
    model: p?.model ?? "",
    quantity: p ? String(p.quantity) : "",
    bought_by: p?.bought_by ?? "",
    received_by: p?.received_by ?? "",
    supplier: p?.supplier ?? "",
    total_cost: p?.total_cost ? String(Number(p.total_cost)) : "",
    receipt: undefined,
  };
}

function PurchaseDialog({
  purchase,
  onClose,
  onReload,
}: {
  purchase: Purchase | null;
  onClose: () => void;
  onReload?: () => void;
}) {
  const m = usePurchaseMutations();
  const [conflict, setConflict] = useState(false);
  const initial = toPurchaseForm(purchase);
  const form = useForm<PurchaseForm>({
    resolver: zodResolver(purchaseSchema),
    defaultValues: initial,
  });
  const e = form.formState.errors;
  const busy = m.create.isPending || m.update.isPending;

  const onError = (err: unknown) => {
    if (err instanceof ApiError && err.code === "EDIT_CONFLICT") setConflict(true);
    else if (err instanceof ApiError && (err.code === "FILE_TOO_LARGE" || err.code === "NOT_A_PDF"))
      form.setError("receipt", { message: err.message });
    else showApiError(err, form.setError);
  };

  const submit = form.handleSubmit((v) => {
    const data = new FormData();
    const text = ["purchased_on", "model", "quantity", "bought_by", "received_by"] as const;
    const optional = ["supplier", "total_cost"] as const;
    const value = (k: (typeof text)[number] | (typeof optional)[number]) =>
      k === "total_cost"
        ? (v.total_cost ?? "").replace(/,/gu, "").trim()
        : String(v[k] ?? "").trim();

    if (!purchase) {
      for (const k of text) data.set(k, value(k));
      for (const k of optional) if (value(k)) data.set(k, value(k));
      if (v.receipt) data.set("receipt", v.receipt);
      m.create.mutate(data, {
        onSuccess: (p) => {
          toast.success(
            `Purchase of ${p.quantity} × ${p.model} recorded. Register its devices next.`,
          );
          onClose();
        },
        onError,
      });
      return;
    }
    // Only what changed; an emptied supplier or cost is sent as "" and cleared (tdrs/T003).
    data.set("version", String(purchase.version));
    for (const k of [...text, ...optional]) {
      const before = k === "total_cost" ? initial.total_cost : String(initial[k] ?? "");
      if (value(k) !== before) data.set(k, value(k));
    }
    if (v.receipt) data.set("receipt", v.receipt);
    if ([...data.keys()].length === 1) {
      onClose();
      return;
    }
    m.update.mutate(
      { id: purchase.id, form: data },
      {
        onSuccess: () => {
          toast.success("Purchase saved.");
          onClose();
        },
        onError,
      },
    );
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{purchase ? "Edit purchase" : "Record purchase"}</DialogTitle>
          <DialogDescription>
            One model per purchase. Register each device's Device ID and serial number afterwards.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Field id="purchase-date" label="Purchase date" required error={e.purchased_on?.message}>
            <FormDatePicker control={form.control} name="purchased_on" max={today()} />
          </Field>
          <Field id="purchase-model" label="Model" required error={e.model?.message}>
            <Input maxLength={100} {...form.register("model")} />
          </Field>
          <Field
            id="purchase-quantity"
            label="Quantity"
            required
            error={e.quantity?.message}
            hint={purchase ? `${purchase.registered_count} already registered.` : undefined}
          >
            <Input inputMode="numeric" className="tabular-nums" {...form.register("quantity")} />
          </Field>
          <Field
            id="purchase-cost"
            label="Total cost (EGP)"
            error={e.total_cost?.message}
            hint="Optional."
          >
            <Input inputMode="decimal" className="tabular-nums" {...form.register("total_cost")} />
          </Field>
          <Field id="purchase-bought" label="Bought by" required error={e.bought_by?.message}>
            <Input maxLength={100} {...form.register("bought_by")} />
          </Field>
          <Field id="purchase-received" label="Received by" required error={e.received_by?.message}>
            <Input maxLength={100} {...form.register("received_by")} />
          </Field>
          <Field
            id="purchase-supplier"
            label="Supplier"
            error={e.supplier?.message}
            hint="Optional."
          >
            <Input maxLength={100} {...form.register("supplier")} />
          </Field>
          <Field
            id="purchase-receipt"
            label={purchase?.receipt_file_id ? "Replace receipt" : "Receipt PDF"}
            error={e.receipt?.message}
            hint="Optional. A PDF of 10 MB or less."
          >
            <Input
              type="file"
              accept="application/pdf,.pdf"
              onChange={(ev) =>
                form.setValue("receipt", ev.target.files?.[0], { shouldValidate: true })
              }
            />
          </Field>
          {conflict && onReload ? (
            <div className="lg:col-span-2">
              <ConflictNotice what="purchase" onReload={onReload} />
            </div>
          ) : null}
          <DialogFooter className="lg:col-span-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={busy}>
              {purchase ? "Save purchase" : "Record purchase"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Registers devices from a purchase a few at a time, up to its quantity (P009 rule 7). */
function RegisterDeviceDialog({ purchase, onClose }: { purchase: Purchase; onClose: () => void }) {
  const m = useDeviceMutations();
  const [added, setAdded] = useState(0);
  const left = purchase.quantity - purchase.registered_count - added;
  const form = useForm<RegisterDeviceForm>({
    resolver: zodResolver(registerDeviceSchema),
    defaultValues: { code: "", serial_number: "" },
  });
  const e = form.formState.errors;

  const submit = form.handleSubmit((v) =>
    m.register.mutate(
      { purchase_id: purchase.id, code: v.code.trim(), serial_number: v.serial_number.trim() },
      {
        onSuccess: (d) => {
          toast.success(`${d.code} registered and In stock.`);
          setAdded((n) => n + 1);
          form.reset({ code: "", serial_number: "" });
          form.setFocus("code");
          if (left - 1 <= 0) onClose();
        },
        onError: (err) => showApiError(err, form.setError),
      },
    ),
  );

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Register device</DialogTitle>
          <DialogDescription>
            {purchase.model}, bought {formatDate(purchase.purchased_on)}.{" "}
            <span className="tabular-nums">
              {left} of {purchase.quantity}
            </span>{" "}
            still to register.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <Field
            id="device-code"
            label="Device ID"
            required
            error={e.code?.message}
            hint="Unique across all devices, like MT-0042."
          >
            <Input maxLength={100} autoComplete="off" {...form.register("code")} />
          </Field>
          <Field id="device-serial" label="Serial number" required error={e.serial_number?.message}>
            <Input maxLength={100} autoComplete="off" {...form.register("serial_number")} />
          </Field>
          <DialogFooter>
            <Button onClick={onClose}>{added > 0 ? "Done" : "Cancel"}</Button>
            <Button type="submit" variant="primary" disabled={m.register.isPending || left <= 0}>
              Register device
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function EditDeviceDialog({
  device,
  onClose,
  onReload,
}: {
  device: Device;
  onClose: () => void;
  onReload: (fresh: Device | null) => void;
}) {
  const m = useDeviceMutations();
  const [conflict, setConflict] = useState(false);
  const form = useForm<RegisterDeviceForm>({
    resolver: zodResolver(registerDeviceSchema),
    defaultValues: { code: device.code, serial_number: device.serial_number },
  });
  const e = form.formState.errors;

  const submit = form.handleSubmit((v) => {
    const patch: { code?: string; serial_number?: string } = {};
    if (v.code.trim() !== device.code) patch.code = v.code.trim();
    if (v.serial_number.trim() !== device.serial_number)
      patch.serial_number = v.serial_number.trim();
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    m.update.mutate(
      { id: device.id, version: device.version, ...patch },
      {
        onSuccess: () => {
          toast.success("Device saved.");
          onClose();
        },
        onError: (err) => {
          if (err instanceof ApiError && err.code === "EDIT_CONFLICT") setConflict(true);
          else showApiError(err, form.setError);
        },
      },
    );
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit device {device.code}</DialogTitle>
          <DialogDescription>
            Fix a typo in the Device ID or serial number. Both stay unique.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <Field id="edit-device-code" label="Device ID" required error={e.code?.message}>
            <Input maxLength={100} autoComplete="off" {...form.register("code")} />
          </Field>
          <Field
            id="edit-device-serial"
            label="Serial number"
            required
            error={e.serial_number?.message}
          >
            <Input maxLength={100} autoComplete="off" {...form.register("serial_number")} />
          </Field>
          {conflict ? (
            <ConflictNotice
              what="device"
              onReload={async () => {
                try {
                  onReload(await api<Device>(`/devices/${device.id}`));
                } catch (err) {
                  showApiError(err);
                }
              }}
            />
          ) : null}
          <DialogFooter>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={m.update.isPending}>
              Save device
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
