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
      // In development React mounts the panel twice, and the first request is aborted at once.
      // Waiting a moment means it is never sent, so one visit writes one log entry.
      await new Promise((resolve) => setTimeout(resolve));
      signal.throwIfAborted();
      const opened = firstCall.current;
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
