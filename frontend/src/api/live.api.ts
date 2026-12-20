// Live data for one In Progress shipment (tasks/T009, P011, tdrs/T005): plain HTTP polling every
// 30 seconds while the shipment page is open. Nothing else in the app polls.
import { useQuery } from "@tanstack/react-query";
import { useRef } from "react";

import { api, ApiError } from "./client";
import type { LiveReading } from "./types";

export const LIVE_POLL_MS = 30_000;

export function useLiveReading(shipmentId: number, enabled: boolean) {
  // The first request of a visit says opened=true so the server logs "live data opened" once and
  // refreshes the session; the 30-second polls after it don't (P011 rule 6, tdrs/T004).
  const firstCall = useRef(true);
  return useQuery({
    queryKey: ["shipment", shipmentId, "live"],
    queryFn: async ({ signal }) => {
      const opened = firstCall.current;
      // Cleared before sending: if this request is aborted (React re-mounting the panel), the
      // retry mustn't log "live data opened" a second time.
      firstCall.current = false;
      return api<LiveReading>(`/shipments/${shipmentId}/live`, {
        query: { opened: opened ? true : undefined },
        // The server refuses cookie requests without it, so a link from another site can't
        // trigger a read (tdrs/T005).
        headers: { "X-Requested-With": "fetch" },
        signal,
      });
    },
    enabled,
    // Leaving the page unmounts the query: TanStack aborts the in-flight request through
    // `signal` and the timer stops. An error stops polling until Retry (no retry spam).
    refetchInterval: (query) => (query.state.status === "error" ? false : LIVE_POLL_MS),
    refetchIntervalInBackground: true,
    retry: false,
    gcTime: 0,
  });
}

export function isNotInProgress(err: unknown): boolean {
  return err instanceof ApiError && err.code === "NOT_IN_PROGRESS";
}
