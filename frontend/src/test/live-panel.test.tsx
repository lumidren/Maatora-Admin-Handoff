// tasks/T009 · P011: the live panel's request and what it shows.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LiveReading } from "@/api/types";
import { LiveReadingPanel } from "@/components/LiveReadingPanel";

const base: LiveReading = {
  shipment_id: 1,
  shipment_code: "S-101",
  temp_min_c: "2.00",
  temp_max_c: "8.00",
  device: { id: 1, code: "DEV-101", serial_number: "SN-101", model: "FMC130" },
  reading: {
    recorded_at: "2026-12-19T12:05:00Z",
    latitude: "30.044420",
    longitude: "31.235712",
    temperature_c: "9.00",
    device_status: "online",
    warning_note: null,
  },
  out_of_range: true,
  is_offline: false,
  warnings: [],
  checked_at: "2026-12-19T12:05:10Z",
};

function stub(body: LiveReading) {
  const fetchMock = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPanel() {
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <LiveReadingPanel shipmentId={1} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("LiveReadingPanel", () => {
  it("asks with X-Requested-With and opened=true, and highlights 9 °C as out of range", async () => {
    const fetchMock = stub(base);
    renderPanel();
    expect(await screen.findByText("9 °C")).toHaveClass("text-destructive");
    expect(screen.getByText("Out of range")).toBeInTheDocument();
    expect(screen.queryByText("Offline")).not.toBeInTheDocument();
    // Cairo time, 24-hour (P012).
    expect(screen.getByText("19 Dec 2026, 14:05")).toBeInTheDocument();

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toBe("/api/v1/shipments/1/live?opened=true");
    expect((init?.headers as Record<string, string>)["X-Requested-With"]).toBe("fetch");
  });

  it("sends one request per visit when React mounts it twice in development", async () => {
    const fetchMock = stub(base);
    render(
      <StrictMode>
        <QueryClientProvider client={new QueryClient()}>
          <LiveReadingPanel shipmentId={1} />
        </QueryClientProvider>
      </StrictMode>,
    );
    expect(await screen.findByText("9 °C")).toBeInTheDocument();
    expect(fetchMock.mock.calls.map(([url]) => String(url))).toEqual([
      "/api/v1/shipments/1/live?opened=true",
    ]);
  });

  it("shows both Offline and Out of range when both hold", async () => {
    stub({ ...base, is_offline: true });
    renderPanel();
    expect(await screen.findByText("Offline")).toBeInTheDocument();
    expect(screen.getByText("Out of range")).toBeInTheDocument();
  });

  it("says No device installed when the truck has no device", async () => {
    stub({ ...base, device: null, reading: null, out_of_range: false, is_offline: true });
    renderPanel();
    expect(await screen.findByText("No device installed")).toBeInTheDocument();
  });

  it("says No readings received yet for a new device", async () => {
    stub({ ...base, reading: null, out_of_range: false, is_offline: true });
    renderPanel();
    expect(await screen.findByText("No readings received yet")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });
});
