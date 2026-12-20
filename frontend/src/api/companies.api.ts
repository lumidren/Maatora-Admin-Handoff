// Companies, contracts and subscriptions (tasks/T004, P003, P004).
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Company, CompanyInput, CompanyListItem, Contract, Page, Subscription } from "./types";

export const PAGE_SIZE = 25;

export const keys = {
  companies: (q: object) => ["companies", q] as const,
  company: (id: number) => ["company", id] as const,
  contracts: (id: number, page: number) => ["company", id, "contracts", page] as const,
  subscriptions: (id: number, page: number) => ["company", id, "subscriptions", page] as const,
};

export interface CompanyQuery {
  search: string;
  status: "all" | "active" | "inactive";
  page: number;
}

export function useCompanies(q: CompanyQuery) {
  return useQuery({
    queryKey: keys.companies(q),
    queryFn: () =>
      api<Page<CompanyListItem>>("/companies", { query: { ...q, page_size: PAGE_SIZE } }),
    placeholderData: keepPreviousData,
  });
}

/** Every company for the shipment form's company Select (Inactive ones are marked there). */
export function useAllCompanies(enabled = true) {
  return useQuery({
    queryKey: ["companies", "all-for-select"],
    queryFn: () =>
      api<Page<CompanyListItem>>("/companies", { query: { status: "all", page_size: 100 } }),
    enabled,
  });
}

export function useCompany(id: number) {
  return useQuery({
    queryKey: keys.company(id),
    queryFn: () => api<Company>(`/companies/${id}`),
    retry: false,
  });
}

export function useCreateCompany() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: CompanyInput) =>
      api<Company>("/companies", { method: "POST", json: input }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["companies"] }),
  });
}

/** PATCH is partial: the Active/Inactive toggle sends only { is_active, version }. */
export function useUpdateCompany(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: Partial<CompanyInput> & { is_active?: boolean; version: number }) =>
      api<Company>(`/companies/${id}`, { method: "PATCH", json: patch }),
    onSuccess: (c) => {
      qc.setQueryData(keys.company(id), c);
      void qc.invalidateQueries({ queryKey: ["companies"] });
    },
  });
}

export function useContracts(id: number, page: number) {
  return useQuery({
    queryKey: keys.contracts(id, page),
    queryFn: () =>
      api<Page<Contract>>(`/companies/${id}/contracts`, {
        query: { page, page_size: PAGE_SIZE },
      }),
    placeholderData: keepPreviousData,
  });
}

/** multipart/form-data: number, contractor_name, signed_on, starts_on, ends_on?, pdf. */
export function useAddContract(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (form: FormData) =>
      api<Contract>(`/companies/${id}/contracts`, { method: "POST", form }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["company", id, "contracts"] }),
  });
}

/** multipart/form-data with version and only the changed fields; pdf replaces the file. */
export function useUpdateContract(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ contractId, form }: { contractId: number; form: FormData }) =>
      api<Contract>(`/companies/${id}/contracts/${contractId}`, { method: "PATCH", form }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["company", id, "contracts"] }),
  });
}

/** Opens inline in a new tab through the authenticated route (P004, tdrs/T004). */
export function contractPdfUrl(companyId: number, contractId: number) {
  return `/api/v1/companies/${companyId}/contracts/${contractId}/pdf`;
}

export function useSubscriptions(id: number, page: number) {
  return useQuery({
    queryKey: keys.subscriptions(id, page),
    queryFn: () =>
      api<Page<Subscription>>(`/companies/${id}/subscriptions`, {
        query: { page, page_size: PAGE_SIZE },
      }),
    placeholderData: keepPreviousData,
  });
}
