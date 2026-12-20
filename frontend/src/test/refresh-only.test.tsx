// P008 rule 9, P010 rule 4, tdrs/T001: shipment lists load once and change only on Refresh,
// even after the window loses and regains focus.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ShipmentsTable } from "@/components/ShipmentsTable";

const fetchMock = vi.fn(
  async (_input: RequestInfo | URL, _init?: RequestInit) =>
    new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 25 }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
);

function renderTable() {
  const qc = new QueryClient({
    defaultOptions: { queries: { refetchOnWindowFocus: false, refetchOnReconnect: false } },
  });
  const router = createMemoryRouter([{ path: "/", element: <ShipmentsTable /> }]);
  return render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  fetchMock.mockClear();
  vi.unstubAllGlobals();
});

describe("shipment list", () => {
  it("doesn't reload on focus, only on Refresh", async () => {
    renderTable();
    await screen.findByText(/No shipments yet/u);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0]?.[0] ?? "")).toMatch(/^\/api\/v1\/shipments\?/u);

    await act(async () => {
      window.dispatchEvent(new Event("visibilitychange"));
      window.dispatchEvent(new Event("focus"));
      window.dispatchEvent(new Event("online"));
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /Refresh/u }));
    await screen.findByText(/No shipments yet/u);
    await act(async () => {});
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
