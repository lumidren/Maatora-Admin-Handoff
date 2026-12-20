// tasks/T004 · P003 rule 6, P004: add a company with both contract dates and all 4 contact
// fields. A contract isn't needed to save it.
import { zodResolver } from "@hookform/resolvers/zod";
import { type UseFormReturn, useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { useCreateCompany } from "@/api/companies.api";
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
import { type CompanyForm, companySchema } from "@/schemas/company.schema";

import { FormDatePicker } from "./DatePicker";
import { Field, showApiError } from "./form";

export const EMPTY_COMPANY: CompanyForm = {
  name: "",
  contract_signed_on: "",
  contract_starts_on: "",
  contact_name: "",
  contact_phone: "",
  contact_email: "",
  contact_address: "",
};

export function CompanyFields({
  form,
  idPrefix,
}: {
  form: UseFormReturn<CompanyForm>;
  idPrefix: string;
}) {
  const { register, formState } = form;
  const e = formState.errors;
  const id = (f: string) => `${idPrefix}-${f}`;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <div className="lg:col-span-2">
        <Field id={id("name")} label="Company name" required error={e.name?.message}>
          <Input autoComplete="organization" {...register("name")} />
        </Field>
      </div>
      <Field
        id={id("signed")}
        label="Contract signed"
        required
        error={e.contract_signed_on?.message}
      >
        <FormDatePicker control={form.control} name="contract_signed_on" />
      </Field>
      <Field
        id={id("starts")}
        label="Contract starts"
        required
        error={e.contract_starts_on?.message}
      >
        <FormDatePicker control={form.control} name="contract_starts_on" />
      </Field>
      <Field id={id("contact")} label="Contact person" required error={e.contact_name?.message}>
        <Input autoComplete="name" {...register("contact_name")} />
      </Field>
      <Field
        id={id("phone")}
        label="Contact phone"
        required
        error={e.contact_phone?.message}
        hint="Without a country code, the number is read as Egyptian (+20)."
      >
        <Input type="tel" autoComplete="tel" {...register("contact_phone")} />
      </Field>
      <Field id={id("email")} label="Contact email" required error={e.contact_email?.message}>
        <Input type="email" autoComplete="email" {...register("contact_email")} />
      </Field>
      <Field id={id("address")} label="Contact address" required error={e.contact_address?.message}>
        <Input autoComplete="street-address" {...register("contact_address")} />
      </Field>
    </div>
  );
}

export function CompanyFormDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const create = useCreateCompany();
  const form = useForm<CompanyForm>({
    resolver: zodResolver(companySchema),
    defaultValues: EMPTY_COMPANY,
  });

  const submit = form.handleSubmit((values) =>
    create.mutate(values, {
      onSuccess: (c) => {
        toast.success(`${c.name} added.`);
        form.reset(EMPTY_COMPANY);
        onOpenChange(false);
        navigate(`/companies/${c.id}`);
      },
      onError: (err) => showApiError(err, form.setError, { ALREADY_EXISTS: "name" }),
    }),
  );

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) form.reset(EMPTY_COMPANY);
        onOpenChange(o);
      }}
    >
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Add company</DialogTitle>
          <DialogDescription>
            Contracts and their signed PDFs are added afterwards.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <CompanyFields form={form} idPrefix="new-company" />
          <DialogFooter>
            <Button
              onClick={() => {
                form.reset(EMPTY_COMPANY);
                onOpenChange(false);
              }}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={create.isPending}>
              Save company
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
