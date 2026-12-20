// A company's last 7 days (tasks/T014, P010). One query, no refetchInterval; the Refresh button
// calls refetch() (tdrs/T001, tdrs/T005).
import { useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type { CompanyActivity } from "./types";

export function useCompanyActivity(companyId: number) {
  return useQuery({
    queryKey: ["company", companyId, "activity"],
    queryFn: () => api<CompanyActivity>(`/companies/${companyId}/activity`),
    staleTime: Infinity,
  });
}
