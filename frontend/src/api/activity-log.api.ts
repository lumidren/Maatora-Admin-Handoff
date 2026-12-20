// The read-only Activity log (tasks/T008, P013): newest first, 25 per page, filtered on the server.
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type { ActivityLogPage } from "./types";

export interface ActivityLogQuery {
  admin_id: string;
  action: string;
  company_id: string;
  /** Cairo calendar days, YYYY-MM-DD; the server reads them in Cairo time. */
  from: string;
  to: string;
  page: number;
}

export const EMPTY_LOG_QUERY: ActivityLogQuery = {
  admin_id: "",
  action: "",
  company_id: "",
  from: "",
  to: "",
  page: 1,
};

export function useActivityLog(q: ActivityLogQuery) {
  return useQuery({
    queryKey: ["activity-log", q],
    queryFn: () => api<ActivityLogPage>("/activity-log", { query: { ...q, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
}
