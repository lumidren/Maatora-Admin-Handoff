// tasks/T004 · P004: the editable profile, contracts newest first with their signed PDFs (add and
// edit, never delete), and the read-only subscriptions.
import { zodResolver } from "@hookform/resolvers/zod";
import { FileTextIcon, PencilIcon, PlusIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import {
  contractPdfUrl,
  PAGE_SIZE,
  useAddContract,
  useContracts,
  useSubscriptions,
  useUpdateCompany,
  useUpdateContract,
} from "@/api/companies.api";
import type { Company, Contract } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cairoDateKey, formatDate, formatMoney } from "@/lib/format";
import {
  type CompanyForm,
  companySchema,
  type ContractEditForm,
  contractEditSchema,
  type ContractForm,
  contractSchema,
} from "@/schemas/company.schema";

import { CompanyFields } from "./CompanyFormDialog";
import { FormDatePicker } from "./DatePicker";
import { Field, showApiError } from "./form";
import { ConflictNotice, EmptyState, ErrorState, Pagination, Plate, SkeletonRows } from "./parts";

function toForm(c: Company): CompanyForm {
  return {
    name: c.name,
    contract_signed_on: c.contract_signed_on,
    contract_starts_on: c.contract_starts_on,
    contact_name: c.contact_name,
    contact_phone: c.contact_phone,
    contact_email: c.contact_email,
    contact_address: c.contact_address,
  };
}

export function ProfileTab({ company, onReload }: { company: Company; onReload: () => void }) {
  return (
    <div className="flex flex-col gap-6">
      <ProfileForm key={company.id} company={company} onReload={onReload} />
      <Contracts companyId={company.id} />
      <Subscriptions companyId={company.id} />
    </div>
  );
}

function ProfileForm({ company, onReload }: { company: Company; onReload: () => void }) {
  const update = useUpdateCompany(company.id);
  const [conflict, setConflict] = useState(false);
  const form = useForm<CompanyForm>({
    resolver: zodResolver(companySchema),
    defaultValues: toForm(company),
  });
  // A newer version arrived (saved here, the Active switch, or a reload): show it, but never
  // throw away edits the admin hasn't saved yet, unless they asked to reload after a conflict.
  const reloading = useRef(false);
  useEffect(() => {
    if (reloading.current || !form.formState.isDirty) {
      form.reset(toForm(company));
      reloading.current = false;
    }
  }, [company, form]);

  const submit = form.handleSubmit((values) => {
    const before = toForm(company);
    const changed = Object.fromEntries(
      Object.entries(values).filter(([k, v]) => before[k as keyof CompanyForm] !== v),
    );
    if (Object.keys(changed).length === 0) {
      toast("Nothing changed.");
      return;
    }
    update.mutate(
      { ...changed, version: company.version },
      {
        onSuccess: () => {
          form.reset(values);
          toast.success("Profile saved.");
        },
        onError: (err) => {
          if (err instanceof ApiError && err.code === "EDIT_CONFLICT") setConflict(true);
          else showApiError(err, form.setError, { ALREADY_EXISTS: "name" });
        },
      },
    );
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Profile</CardTitle>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <CompanyFields form={form} idPrefix="profile" />
          {conflict ? (
            <ConflictNotice
              what="company"
              onReload={() => {
                reloading.current = true;
                setConflict(false);
                onReload();
              }}
            />
          ) : null}
          <div className="flex justify-end">
            <Button
              type="submit"
              variant="primary"
              disabled={update.isPending || !form.formState.isDirty}
            >
              Save profile
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function Contracts({ companyId }: { companyId: number }) {
  const [page, setPage] = useState(1);
  const contracts = useContracts(companyId, page);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Contract | null>(null);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Contracts</CardTitle>
        <Button onClick={() => setAdding(true)}>
          <PlusIcon aria-hidden="true" />
          Add contract
        </Button>
      </CardHeader>
      {contracts.isError ? (
        <ErrorState message="Couldn't load the contracts." onRetry={() => contracts.refetch()} />
      ) : contracts.data?.total === 0 ? (
        <EmptyState message="No contracts yet. Add the first signed contract with its PDF." />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Number</TableHead>
                <TableHead>Signed by</TableHead>
                <TableHead>Signed</TableHead>
                <TableHead>Starts</TableHead>
                <TableHead>Ends</TableHead>
                <TableHead>Signed PDF</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {contracts.isPending ? (
                <SkeletonRows cols={7} rows={2} />
              ) : (
                contracts.data.items.map((k) => (
                  <TableRow key={k.id}>
                    <TableCell className="font-medium">{k.number}</TableCell>
                    <TableCell>{k.contractor_name}</TableCell>
                    <TableCell>{formatDate(k.signed_on)}</TableCell>
                    <TableCell>{formatDate(k.starts_on)}</TableCell>
                    <TableCell>{k.ends_on ? formatDate(k.ends_on) : "No end date"}</TableCell>
                    <TableCell>
                      <a
                        href={contractPdfUrl(companyId, k.id)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 underline underline-offset-4"
                      >
                        <FileTextIcon className="size-4" aria-hidden="true" />
                        Open PDF
                        <span className="sr-only">
                          {" "}
                          for contract {k.number} (opens in a new tab)
                        </span>
                      </a>
                      <span className="block max-w-48 text-xs break-words whitespace-normal text-muted-foreground">
                        {k.pdf_original_name} · {formatSize(k.pdf_size_bytes)}
                      </span>
                    </TableCell>
                    <TableCell className="text-right">
                      <Button size="sm" variant="ghost" onClick={() => setEditing(k)}>
                        <PencilIcon aria-hidden="true" />
                        Edit
                        <span className="sr-only"> contract {k.number}</span>
                      </Button>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {contracts.data ? (
            <Pagination
              page={page}
              pageSize={PAGE_SIZE}
              total={contracts.data.total}
              onPage={setPage}
            />
          ) : null}
        </>
      )}
      <AddContractDialog companyId={companyId} open={adding} onOpenChange={setAdding} />
      {editing ? (
        <EditContractDialog
          key={`${editing.id}-${editing.version}`}
          companyId={companyId}
          contract={editing}
          onClose={() => setEditing(null)}
          onReload={async () => {
            const fresh = await contracts.refetch();
            setEditing(fresh.data?.items.find((k) => k.id === editing.id) ?? null);
          }}
        />
      ) : null}
    </Card>
  );
}

const EMPTY_CONTRACT = {
  number: "",
  contractor_name: "",
  signed_on: "",
  starts_on: "",
  ends_on: "",
};

/** FILE_TOO_LARGE and NOT_A_PDF go under the file field; a duplicate number under the number. */
function contractError(err: unknown, setError: (f: "file" | "number", m: string) => void) {
  if (err instanceof ApiError && (err.code === "FILE_TOO_LARGE" || err.code === "NOT_A_PDF")) {
    setError("file", err.message);
    return true;
  }
  if (err instanceof ApiError && err.code === "ALREADY_EXISTS") {
    setError("number", err.message);
    return true;
  }
  return false;
}

function ContractFields({
  idPrefix,
  control,
  register,
  errors,
  onFile,
  fileRequired,
}: {
  idPrefix: string;
  control: ReturnType<typeof useForm<ContractForm>>["control"];
  register: ReturnType<typeof useForm<ContractForm>>["register"];
  errors: Partial<Record<keyof ContractForm, { message?: string }>>;
  onFile: (f: File | undefined) => void;
  fileRequired: boolean;
}) {
  const id = (f: string) => `${idPrefix}-${f}`;
  return (
    <>
      <Field id={id("number")} label="Contract number" required error={errors.number?.message}>
        <Input {...register("number")} />
      </Field>
      <Field id={id("by")} label="Signed by" required error={errors.contractor_name?.message}>
        <Input {...register("contractor_name")} />
      </Field>
      <Field id={id("signed")} label="Signed" required error={errors.signed_on?.message}>
        <FormDatePicker control={control} name="signed_on" />
      </Field>
      <Field id={id("starts")} label="Starts" required error={errors.starts_on?.message}>
        <FormDatePicker control={control} name="starts_on" />
      </Field>
      <Field id={id("ends")} label="Ends" error={errors.ends_on?.message} hint="Optional.">
        <FormDatePicker control={control} name="ends_on" clearable />
      </Field>
      <Field
        id={id("file")}
        label={fileRequired ? "Signed PDF" : "Replace PDF"}
        required={fileRequired}
        error={errors.file?.message}
        hint={fileRequired ? "10 MB at most." : "Optional. The old PDF is kept in the history."}
      >
        <Input
          type="file"
          accept="application/pdf,.pdf"
          onChange={(ev) => onFile(ev.target.files?.[0])}
        />
      </Field>
    </>
  );
}

function AddContractDialog({
  companyId,
  open,
  onOpenChange,
}: {
  companyId: number;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const add = useAddContract(companyId);
  const form = useForm<ContractForm>({
    resolver: zodResolver(contractSchema),
    defaultValues: EMPTY_CONTRACT as ContractForm,
  });

  const submit = form.handleSubmit((v) => {
    const data = new FormData();
    data.set("number", v.number);
    data.set("contractor_name", v.contractor_name);
    data.set("signed_on", v.signed_on);
    data.set("starts_on", v.starts_on);
    if (v.ends_on) data.set("ends_on", v.ends_on);
    data.set("pdf", v.file);
    add.mutate(data, {
      onSuccess: () => {
        toast.success(`Contract ${v.number} added.`);
        form.reset(EMPTY_CONTRACT as ContractForm);
        onOpenChange(false);
      },
      onError: (err) => {
        if (!contractError(err, (f, m) => form.setError(f, { message: m }))) {
          showApiError(err, form.setError);
        }
      },
    });
  });

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) form.reset(EMPTY_CONTRACT as ContractForm);
        onOpenChange(o);
      }}
    >
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Add contract</DialogTitle>
          <DialogDescription>
            Attach the signed contract as a PDF of 10 MB or less.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <ContractFields
            idPrefix="contract-new"
            control={form.control}
            register={form.register}
            errors={form.formState.errors}
            fileRequired
            onFile={(f) => {
              if (f) form.setValue("file", f, { shouldValidate: true });
            }}
          />
          <DialogFooter className="lg:col-span-2">
            <Button
              onClick={() => {
                form.reset(EMPTY_CONTRACT as ContractForm);
                onOpenChange(false);
              }}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={add.isPending}>
              Save contract
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function EditContractDialog({
  companyId,
  contract,
  onClose,
  onReload,
}: {
  companyId: number;
  contract: Contract;
  onClose: () => void;
  onReload: () => void;
}) {
  const update = useUpdateContract(companyId);
  const [conflict, setConflict] = useState(false);
  const initial: ContractEditForm = {
    number: contract.number,
    contractor_name: contract.contractor_name,
    signed_on: contract.signed_on,
    starts_on: contract.starts_on,
    ends_on: contract.ends_on ?? "",
    file: undefined,
  };
  const form = useForm<ContractEditForm>({
    resolver: zodResolver(contractEditSchema),
    defaultValues: initial,
  });

  const submit = form.handleSubmit((v) => {
    const data = new FormData();
    data.set("version", String(contract.version));
    for (const key of ["number", "contractor_name", "signed_on", "starts_on"] as const) {
      if (v[key] !== initial[key]) data.set(key, v[key]);
    }
    // An empty end date clears it (the API reads "" as no end date).
    if (v.ends_on !== initial.ends_on) data.set("ends_on", v.ends_on);
    if (v.file) data.set("pdf", v.file);
    if ([...data.keys()].length === 1) {
      toast("Nothing changed.");
      return;
    }
    update.mutate(
      { contractId: contract.id, form: data },
      {
        onSuccess: () => {
          toast.success(`Contract ${v.number} saved.`);
          onClose();
        },
        onError: (err) => {
          if (err instanceof ApiError && err.code === "EDIT_CONFLICT") setConflict(true);
          else if (!contractError(err, (f, m) => form.setError(f, { message: m }))) {
            showApiError(err, form.setError);
          }
        },
      },
    );
  });

  return (
    <Dialog open onOpenChange={(o) => (o ? null : onClose())}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Edit contract {contract.number}</DialogTitle>
          <DialogDescription>Contracts can be edited but never deleted.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <ContractFields
            idPrefix={`contract-${contract.id}`}
            control={form.control as unknown as ReturnType<typeof useForm<ContractForm>>["control"]}
            register={
              form.register as unknown as ReturnType<typeof useForm<ContractForm>>["register"]
            }
            errors={form.formState.errors}
            fileRequired={false}
            onFile={(f) => form.setValue("file", f, { shouldValidate: true })}
          />
          {conflict ? (
            <div className="lg:col-span-2">
              <ConflictNotice what="contract" onReload={onReload} />
            </div>
          ) : null}
          <DialogFooter className="lg:col-span-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={update.isPending}>
              Save contract
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** A subscription is Active until its end date has passed (Cairo calendar day). */
function isActiveSubscription(endsOn: string | null): boolean {
  return endsOn === null || endsOn >= cairoDateKey(new Date());
}

function Subscriptions({ companyId }: { companyId: number }) {
  const [page, setPage] = useState(1);
  const subs = useSubscriptions(companyId, page);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Subscriptions</CardTitle>
        <span className="text-xs text-muted-foreground">
          Read-only. Created when a device is installed.
        </span>
      </CardHeader>
      {subs.isError ? (
        <ErrorState message="Couldn't load the subscriptions." onRetry={() => subs.refetch()} />
      ) : subs.data?.total === 0 ? (
        <EmptyState message="No subscriptions yet. They start when a device is installed in a truck." />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Device</TableHead>
                <TableHead>Truck</TableHead>
                <TableHead>Starts</TableHead>
                <TableHead>Ends</TableHead>
                <TableHead className="text-right">Monthly fee</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {subs.isPending ? (
                <SkeletonRows cols={6} rows={2} />
              ) : (
                subs.data.items.map((s) => {
                  const active = isActiveSubscription(s.ends_on ?? null);
                  return (
                    <TableRow key={s.id}>
                      <TableCell>
                        <span className="font-medium">{s.device_code}</span>
                        <span className="block text-xs text-muted-foreground">
                          {s.device_model}
                        </span>
                      </TableCell>
                      <TableCell>
                        <Plate value={s.truck_plate} />
                      </TableCell>
                      <TableCell>{formatDate(s.starts_on)}</TableCell>
                      <TableCell>{s.ends_on ? formatDate(s.ends_on) : "—"}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatMoney(s.monthly_amount)}
                      </TableCell>
                      <TableCell>
                        <Badge variant={active ? "success" : "neutral"}>
                          {active ? "Active" : "Ended"}
                        </Badge>
                      </TableCell>
                    </TableRow>
                  );
                })
              )}
            </TableBody>
          </Table>
          {subs.data ? (
            <Pagination page={page} pageSize={PAGE_SIZE} total={subs.data.total} onPage={setPage} />
          ) : null}
        </>
      )}
    </Card>
  );
}
