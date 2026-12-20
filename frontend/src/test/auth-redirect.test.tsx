// tasks/T003 · P002: when an open session is invalidated by CLI deactivate-admin
// (401 UNAUTHENTICATED) or set-password (401 SESSION_EXPIRED), the client clears cached
// queries and sends the admin back to /sign-in (with ?expired=1 on SESSION_EXPIRED).
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, setUnauthenticatedHandler } from "@/api/client";
import { SignInPage } from "@/pages/SignInPage";

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  setUnauthenticatedHandler(null);
  vi.unstubAllGlobals();
});

describe("T003 session invalidation redirect", () => {
  it("clears cache and redirects to /sign-in on 401 UNAUTHENTICATED (deactivate-admin)", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["companies"], { items: [{ id: 1, name: "Nile Fresh" }] });

    const router = createMemoryRouter(
      [
        { path: "/sign-in", element: <SignInPage /> },
        { path: "/companies", element: <div>Protected companies</div> },
      ],
      { initialEntries: ["/companies"] },
    );

    setUnauthenticatedHandler((code) => {
      qc.clear();
      if (router.state.location.pathname !== "/sign-in") {
        void router.navigate(code === "SESSION_EXPIRED" ? "/sign-in?expired=1" : "/sign-in", {
          replace: true,
        });
      }
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(401, {
          error: { code: "UNAUTHENTICATED", message: "Account is inactive", details: null },
        }),
      ),
    );

    render(
      <QueryClientProvider client={qc}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );

    await act(async () => {
      await expect(api("/companies")).rejects.toThrow(/Account is inactive/u);
    });
    expect(qc.getQueryData(["companies"])).toBeUndefined();
    await waitFor(() => expect(router.state.location.pathname).toBe("/sign-in"));
    expect(router.state.location.search).toBe("");
    await screen.findByRole("heading", { name: /Sign in to the admin dashboard/u });
  });

  it("clears cache and redirects to /sign-in?expired=1 on 401 SESSION_EXPIRED (set-password)", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["companies"], { items: [{ id: 1, name: "Nile Fresh" }] });

    const router = createMemoryRouter(
      [
        { path: "/sign-in", element: <SignInPage /> },
        { path: "/companies", element: <div>Protected companies</div> },
      ],
      { initialEntries: ["/companies"] },
    );

    setUnauthenticatedHandler((code) => {
      qc.clear();
      if (router.state.location.pathname !== "/sign-in") {
        void router.navigate(code === "SESSION_EXPIRED" ? "/sign-in?expired=1" : "/sign-in", {
          replace: true,
        });
      }
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(401, {
          error: { code: "SESSION_EXPIRED", message: "Session expired", details: null },
        }),
      ),
    );

    render(
      <QueryClientProvider client={qc}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );

    await act(async () => {
      await expect(api("/companies")).rejects.toThrow(/Session expired/u);
    });
    expect(qc.getQueryData(["companies"])).toBeUndefined();
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/sign-in");
      expect(router.state.location.search).toBe("?expired=1");
    });
    await screen.findByText(/Your session expired\. Sign in again to continue\./u);
  });
});
