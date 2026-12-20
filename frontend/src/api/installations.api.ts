// Installations and alerts for one company (tasks/T007, P007, P014). Every write sends the
// company_id the admin is looking at, so a device that moved meanwhile answers 409 EDIT_CONFLICT.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { DeviceAlert, Installation, Page } from "./types";

export const INSTALL_PAGE_SIZE = 25;

export function useInstallations(companyId: number, page: number) {
  return useQuery({
    queryKey: ["company", companyId, "installations", page],
    queryFn: () =>
      api<Page<Installation>>(`/companies/${companyId}/devices`, {
        query: { page, page_size: INSTALL_PAGE_SIZE },
      }),
    placeholderData: keepPreviousData,
  });
}

export type AlertFilter = "open" | "resolved" | "all";

export function useAlerts(companyId: number, status: AlertFilter, page: number) {
  return useQuery({
    queryKey: ["company", companyId, "alerts", status, page],
    queryFn: () =>
      api<Page<DeviceAlert>>(`/companies/${companyId}/alerts`, {
        query: { status, page, page_size: INSTALL_PAGE_SIZE },
      }),
    placeholderData: keepPreviousData,
  });
}

export interface InstallInput {
  deviceId: number;
  truck_id: number;
  installer_name: string;
  installer_phone: string;
  installed_on: string;
}

export interface RemoveInput {
  deviceId: number;
  removed_by_name: string;
  removed_by_phone: string;
  removed_on: string;
}

export function useInstallationMutations(companyId: number) {
  const qc = useQueryClient();
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["company", companyId] });
    void qc.invalidateQueries({ queryKey: ["companies"] });
    void qc.invalidateQueries({ queryKey: ["devices"] });
    void qc.invalidateQueries({ queryKey: ["shipments"] });
    void qc.invalidateQueries({ queryKey: ["shipment"] });
  };
  return {
    install: useMutation({
      mutationFn: ({ deviceId, ...body }: InstallInput) =>
        api<Installation>(`/devices/${deviceId}/install`, {
          method: "POST",
          json: { ...body, company_id: companyId },
        }),
      onSuccess: done,
    }),
    remove: useMutation({
      mutationFn: ({ deviceId, ...body }: RemoveInput) =>
        api<Installation>(`/devices/${deviceId}/remove`, {
          method: "POST",
          json: { ...body, company_id: companyId },
        }),
      onSuccess: done,
    }),
    acknowledge: useMutation({
      mutationFn: (alertId: number) =>
        api<DeviceAlert>(`/alerts/${alertId}/acknowledge`, {
          method: "POST",
          json: { company_id: companyId },
        }),
      onSuccess: () => qc.invalidateQueries({ queryKey: ["company", companyId, "alerts"] }),
    }),
  };
}
