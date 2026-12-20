// Shipments (tasks/T012, tasks/T013). No refetchInterval: lists change only when Refresh is
// clicked (P008 rule 9). Focus and reconnect refetching are off in main.tsx.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Page, Shipment, ShipmentInput, ShipmentStatus } from "./types";

export interface ShipmentQuery {
  search: string;
  status: "all" | ShipmentStatus;
  page: number;
}

export function useShipments(q: ShipmentQuery, companyId?: number) {
  const path = companyId ? `/companies/${companyId}/shipments` : "/shipments";
  return useQuery({
    queryKey: ["shipments", companyId ?? "all", q],
    queryFn: () => api<Page<Shipment>>(path, { query: { ...q, page_size: 25 } }),
    staleTime: Infinity,
  });
}

export function useShipment(id: number) {
  return useQuery({
    queryKey: ["shipment", id],
    queryFn: () => api<Shipment>(`/shipments/${id}`),
    retry: false,
  });
}

export interface TransitionInput {
  id: number;
  to: ShipmentStatus;
  version: number;
  reason?: string;
}

export function useShipmentMutations() {
  const qc = useQueryClient();
  const done = (s: Shipment) => {
    qc.setQueryData(["shipment", s.id], s);
    void qc.invalidateQueries({ queryKey: ["shipments"] });
    void qc.invalidateQueries({ queryKey: ["companies"] });
    if (s.company_id) void qc.invalidateQueries({ queryKey: ["company", s.company_id] });
  };
  return {
    create: useMutation({
      mutationFn: (input: ShipmentInput & { status: "draft" | "planned" }) =>
        api<Shipment>("/shipments", { method: "POST", json: input }),
      onSuccess: done,
    }),
    update: useMutation({
      mutationFn: ({ id, ...patch }: Partial<ShipmentInput> & { id: number; version: number }) =>
        api<Shipment>(`/shipments/${id}`, { method: "PATCH", json: patch }),
      onSuccess: done,
    }),
    move: useMutation({
      mutationFn: ({ id, ...body }: TransitionInput) =>
        api<Shipment>(`/shipments/${id}/transition`, { method: "POST", json: body }),
      onSuccess: done,
    }),
  };
}
