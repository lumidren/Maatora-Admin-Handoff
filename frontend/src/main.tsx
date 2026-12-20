import "./styles/app.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router";
import { toast } from "sonner";

import { ApiError, setUnauthenticatedHandler } from "./api/client";
import { AppShell } from "./components/AppShell";
import { Toaster } from "./components/ui/sonner";
import { ActivityLogPage } from "./pages/ActivityLogPage";
import { CompaniesPage } from "./pages/CompaniesPage";
import { CompanyDetailPage } from "./pages/CompanyDetailPage";
import { DeviceStockPage } from "./pages/DeviceStockPage";
import { NotYetPage } from "./pages/NotYetPage";
import { ShipmentDetailPage } from "./pages/ShipmentDetailPage";
import { ShipmentsPage } from "./pages/ShipmentsPage";
import { SignInPage } from "./pages/SignInPage";

// tdrs/T001: one QueryClient; nothing reloads on window focus or reconnect, so lists and the
// 7-day stats change only when Refresh is clicked (P008, P010, P011).
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
    },
  },
});

const router = createBrowserRouter([
  { path: "/sign-in", element: <SignInPage /> },
  {
    // AppShell checks GET /auth/me and sends visitors who aren't signed in to /sign-in.
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/companies" replace /> },
      { path: "companies", element: <CompaniesPage /> },
      { path: "companies/:companyId/:tab?", element: <CompanyDetailPage /> },
      { path: "shipments", element: <ShipmentsPage /> },
      { path: "shipments/:shipmentId", element: <ShipmentDetailPage /> },
      { path: "stock", element: <DeviceStockPage /> },
      { path: "activity-log", element: <ActivityLogPage /> },
      { path: "*", element: <NotYetPage title="Page not found" /> },
    ],
  },
]);

// tasks/T003: any 401 clears every cached record and goes to /sign-in (replacing history, so
// Back shows no data); SESSION_EXPIRED adds the "session expired" notice.
setUnauthenticatedHandler((code) => {
  toast.dismiss();
  queryClient.clear();
  if (window.location.pathname !== "/sign-in") {
    void router.navigate(code === "SESSION_EXPIRED" ? "/sign-in?expired=1" : "/sign-in", {
      replace: true,
    });
  }
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
      <Toaster />
    </QueryClientProvider>
  </StrictMode>,
);
