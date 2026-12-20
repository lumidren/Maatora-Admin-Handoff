// Shared by trucks.api.ts (tasks/T005) and drivers.api.ts (tasks/T011): both use the same five
// routes under /companies/{id}/trucks or /companies/{id}/drivers.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Page } from "./types";

export interface FleetQuery {
  search: string;
  show_archived: boolean;
  page: number;
}

export function makeFleetHooks<Item, Input>(kind: "trucks" | "drivers") {
  const base = (companyId: number) => `/companies/${companyId}/${kind}`;

  function useList(companyId: number, q: FleetQuery) {
    return useQuery({
      queryKey: ["company", companyId, kind, q],
      queryFn: () => api<Page<Item>>(base(companyId), { query: { ...q, page_size: 25 } }),
      placeholderData: keepPreviousData,
    });
  }

  /** Only the company's active ones (P008: the shipment form offers no others). */
  function useActive(companyId: number | null) {
    return useQuery({
      queryKey: ["company", companyId, kind, "active"],
      queryFn: () => api<Page<Item>>(base(companyId!), { query: { page_size: 100 } }),
      enabled: companyId !== null,
    });
  }

  function useMutations(companyId: number) {
    const qc = useQueryClient();
    const refresh = () => {
      void qc.invalidateQueries({ queryKey: ["company", companyId] });
      void qc.invalidateQueries({ queryKey: ["companies"] });
      void qc.invalidateQueries({ queryKey: ["shipments"] });
      void qc.invalidateQueries({ queryKey: ["shipment"] });
    };
    return {
      create: useMutation({
        mutationFn: (input: Input) => api<Item>(base(companyId), { method: "POST", json: input }),
        onSuccess: refresh,
      }),
      update: useMutation({
        mutationFn: ({ id, ...patch }: Partial<Input> & { id: number; version: number }) =>
          api<Item>(`${base(companyId)}/${id}`, { method: "PATCH", json: patch }),
        onSuccess: refresh,
      }),
      archive: useMutation({
        mutationFn: ({ id, confirm }: { id: number; confirm: boolean }) =>
          api<Item>(`${base(companyId)}/${id}`, { method: "DELETE", query: { confirm } }),
        onSuccess: refresh,
      }),
      restore: useMutation({
        mutationFn: (id: number) =>
          api<Item>(`${base(companyId)}/${id}/restore`, { method: "POST" }),
        onSuccess: refresh,
      }),
    };
  }

  return { useList, useActive, useMutations };
}
