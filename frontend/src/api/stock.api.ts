// Device stock: purchases and devices (tasks/T006, P009). Device stock is the one source of truth
// for every unit; installing it (tasks/T007) keeps the same device record.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Device, DeviceStatus, Page, Purchase } from "./types";

export const STOCK_PAGE_SIZE = 25;

export interface DeviceQuery {
  search: string;
  status: "all" | DeviceStatus;
  show_archived: boolean;
  page: number;
}

export interface MarkFaultInput {
  id: number;
  fault_on: string;
  fault_note: string;
  company_id?: number;
  removed_by_name?: string;
  removed_by_phone?: string;
}

/** Anything that changes a device can change counts, alerts and installations elsewhere too. */
function invalidateStock(qc: ReturnType<typeof useQueryClient>) {
  void qc.invalidateQueries({ queryKey: ["devices"] });
  void qc.invalidateQueries({ queryKey: ["purchases"] });
  void qc.invalidateQueries({ queryKey: ["company"] });
  void qc.invalidateQueries({ queryKey: ["companies"] });
  void qc.invalidateQueries({ queryKey: ["shipments"] });
  void qc.invalidateQueries({ queryKey: ["shipment"] });
}

export function useDevices(q: DeviceQuery, enabled = true) {
  return useQuery({
    queryKey: ["devices", q],
    queryFn: () => api<Page<Device>>("/devices", { query: { ...q, page_size: STOCK_PAGE_SIZE } }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** In stock devices for the Install dialog (tasks/T007: page_size 100 with search). */
export function useInStockDevices(search: string, enabled: boolean) {
  return useQuery({
    queryKey: ["devices", "in-stock-pick", search],
    queryFn: () =>
      api<Page<Device>>("/devices", {
        query: { status: "in_stock", search, page_size: 100 },
      }),
    enabled,
  });
}

export function usePurchases(page: number) {
  return useQuery({
    queryKey: ["purchases", page],
    queryFn: () =>
      api<Page<Purchase>>("/purchases", { query: { page, page_size: STOCK_PAGE_SIZE } }),
    placeholderData: keepPreviousData,
  });
}

export function useDeviceMutations() {
  const qc = useQueryClient();
  const done = () => invalidateStock(qc);
  return {
    register: useMutation({
      mutationFn: (input: { purchase_id: number; code: string; serial_number: string }) =>
        api<Device>("/devices", { method: "POST", json: input }),
      onSuccess: done,
    }),
    update: useMutation({
      mutationFn: ({
        id,
        ...patch
      }: {
        id: number;
        version: number;
        code?: string;
        serial_number?: string;
      }) => api<Device>(`/devices/${id}`, { method: "PATCH", json: patch }),
      onSuccess: done,
    }),
    // An installed device also needs who took it out of the truck and the company it was in; the
    // server ends its installation and subscription and opens an alert (P007 rule 7, P014).
    markFault: useMutation({
      mutationFn: ({ id, ...body }: MarkFaultInput) =>
        api<Device>(`/devices/${id}/mark-fault`, { method: "POST", json: body }),
      onSuccess: done,
    }),
    markRepaired: useMutation({
      mutationFn: (id: number) => api<Device>(`/devices/${id}/mark-repaired`, { method: "POST" }),
      onSuccess: done,
    }),
    archive: useMutation({
      mutationFn: (id: number) => api<Device>(`/devices/${id}`, { method: "DELETE" }),
      onSuccess: done,
    }),
    restore: useMutation({
      mutationFn: (id: number) => api<Device>(`/devices/${id}/restore`, { method: "POST" }),
      onSuccess: done,
    }),
  };
}

/** multipart/form-data; PATCH sends version plus only the changed fields (tdrs/T003). */
export function usePurchaseMutations() {
  const qc = useQueryClient();
  return {
    create: useMutation({
      mutationFn: (form: FormData) => api<Purchase>("/purchases", { method: "POST", form }),
      onSuccess: () => qc.invalidateQueries({ queryKey: ["purchases"] }),
    }),
    update: useMutation({
      mutationFn: ({ id, form }: { id: number; form: FormData }) =>
        api<Purchase>(`/purchases/${id}`, { method: "PATCH", form }),
      onSuccess: () => invalidateStock(qc),
    }),
  };
}

export function receiptUrl(purchaseId: number) {
  return `/api/v1/purchases/${purchaseId}/receipt`;
}
