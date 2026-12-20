// components.md "Layout shell": a 240 px navigation column with the four places from P001,
// the signed-in admin's full name and Sign out at the bottom; the page on the right.
import { LogOutIcon } from "lucide-react";
import { Navigate, NavLink, Outlet, useNavigate } from "react-router";
import { toast } from "sonner";

import { useMe, useSignOut } from "@/api/auth.api";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

import { ErrorState } from "./parts";

const PLACES = [
  { to: "/companies", label: "Companies" },
  { to: "/shipments", label: "Shipments" },
  { to: "/stock", label: "Device stock" },
  { to: "/activity-log", label: "Activity log" },
];

export function AppShell() {
  const me = useMe();
  const signOut = useSignOut();
  const navigate = useNavigate();

  // tasks/T003 route guard: nothing protected renders until GET /auth/me says who is signed in.
  if (me.isError) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return (
        <Navigate
          to={me.error.code === "SESSION_EXPIRED" ? "/sign-in?expired=1" : "/sign-in"}
          replace
        />
      );
    }
    return (
      <main className="p-6">
        <ErrorState message="Couldn't reach the server." onRetry={() => me.refetch()} />
      </main>
    );
  }
  if (me.isPending) {
    return (
      <div className="flex min-h-dvh items-center justify-center" aria-busy="true">
        <Skeleton className="h-8 w-48" />
      </div>
    );
  }

  return (
    <div className="flex min-h-dvh">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-background focus:p-2"
      >
        Skip to content
      </a>
      <aside className="sticky top-0 flex h-dvh w-(--layout-sidebar) shrink-0 flex-col border-r border-divider bg-background">
        <div className="px-6 py-6 text-lg font-bold">Maatora</div>
        <nav aria-label="Main" className="flex flex-col gap-1 px-3">
          {PLACES.map((p) => (
            <NavLink
              key={p.to}
              to={p.to}
              className={({ isActive }) =>
                cn(
                  "rounded-md px-3 py-2 text-sm text-foreground hover:bg-muted",
                  isActive && "bg-muted font-bold",
                )
              }
            >
              {p.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto flex flex-col gap-2 border-t border-divider p-4">
          <span className="truncate text-sm font-medium">{me.data.full_name}</span>
          <span className="truncate text-xs text-muted-foreground">{me.data.email}</span>
          <Button
            size="sm"
            variant="ghost"
            className="justify-start"
            disabled={signOut.isPending}
            onClick={() =>
              signOut.mutate(undefined, {
                onSettled: () => {
                  toast.dismiss();
                  navigate("/sign-in", { replace: true });
                },
              })
            }
          >
            <LogOutIcon aria-hidden="true" />
            Sign out
          </Button>
        </div>
      </aside>
      <main id="main" className="min-w-0 flex-1">
        <div className="mx-auto flex max-w-(--layout-content-max) flex-col gap-6 p-6">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
