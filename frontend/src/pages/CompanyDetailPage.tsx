// tasks/T004 · P003 rules 8–9: the company page with its seven tabs, each scoped to this company.
import { ArrowLeftIcon } from "lucide-react";
import { Link, Navigate, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { useCompany, useUpdateCompany } from "@/api/companies.api";
import { ActivityTab } from "@/components/ActivityTab";
import { AlertsTab } from "@/components/AlertsTab";
import { DevicesTab } from "@/components/DevicesTab";
import { DriversTab } from "@/components/DriversTab";
import { showApiError } from "@/components/form";
import { ActiveBadge, ErrorState, PageHeader } from "@/components/parts";
import { ProfileTab } from "@/components/ProfileTab";
import { TrucksTab } from "@/components/TrucksTab";
import { ShipmentsTable } from "@/components/ShipmentsTable";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import { NotYetPage } from "./NotYetPage";

const TABS = [
  { key: "profile", label: "Profile & Contract" },
  { key: "trucks", label: "Trucks" },
  { key: "drivers", label: "Drivers" },
  { key: "devices", label: "Devices" },
  { key: "shipments", label: "Shipments" },
  { key: "activity", label: "Activity (7 days)" },
  { key: "alerts", label: "Alerts" },
] as const;

export function CompanyDetailPage() {
  const params = useParams();
  const companyId = Number(params.companyId);
  // A typed address like /companies/abc can't be a company.
  if (!Number.isSafeInteger(companyId) || companyId < 1) {
    return <NotYetPage title="Company not found" />;
  }
  return <CompanyDetail key={companyId} companyId={companyId} tabParam={params.tab} />;
}

function CompanyDetail({ companyId, tabParam }: { companyId: number; tabParam?: string }) {
  const navigate = useNavigate();
  const params = { tab: tabParam };
  const tab = TABS.some((t) => t.key === params.tab) ? params.tab! : "profile";
  const company = useCompany(companyId);
  const update = useUpdateCompany(companyId);
  // An unknown tab in the address (/companies/1/foo) goes to the company's first tab.
  const badTab = tabParam !== undefined && tab !== tabParam;

  if (company.isPending) {
    return (
      <div className="flex flex-col gap-4" aria-busy="true">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-10 w-full" />
      </div>
    );
  }
  if (company.isError) {
    if (company.error instanceof ApiError && company.error.status === 404) {
      return <NotYetPage title="Company not found" />;
    }
    return <ErrorState message="Couldn't load this company." onRetry={() => company.refetch()} />;
  }

  if (badTab) return <Navigate to={`/companies/${companyId}`} replace />;

  const c = company.data;
  return (
    <>
      <Link
        to="/companies"
        className="inline-flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeftIcon className="size-4" aria-hidden="true" /> Companies
      </Link>
      <PageHeader
        documentTitle={c.name}
        title={
          <span className="flex items-center gap-3">
            {c.name} <ActiveBadge active={c.is_active} />
          </span>
        }
        action={
          <div className="flex items-center gap-3">
            <Switch
              id="company-active"
              checked={c.is_active}
              disabled={update.isPending}
              onCheckedChange={(checked) =>
                update.mutate(
                  { is_active: checked, version: c.version },
                  {
                    onSuccess: (n) =>
                      toast.success(`${n.name} is now ${n.is_active ? "Active" : "Inactive"}.`),
                    onError: (err) => {
                      showApiError(err);
                      if (err instanceof ApiError && err.code === "EDIT_CONFLICT")
                        void company.refetch();
                    },
                  },
                )
              }
            />
            <Label htmlFor="company-active">Active</Label>
          </div>
        }
      >
        {!c.is_active ? (
          <p className="text-xs text-muted-foreground">
            Inactive: still editable, but its shipments can't become Planned.
          </p>
        ) : null}
      </PageHeader>

      <Tabs
        value={tab}
        onValueChange={(t) => navigate(`/companies/${companyId}/${t}`, { replace: true })}
      >
        <TabsList aria-label="Company sections">
          {TABS.map((t) => (
            <TabsTrigger key={t.key} value={t.key}>
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="profile">
          <ProfileTab company={c} onReload={() => void company.refetch()} />
        </TabsContent>
        <TabsContent value="trucks">
          <TrucksTab companyId={companyId} />
        </TabsContent>
        <TabsContent value="drivers">
          <DriversTab companyId={companyId} />
        </TabsContent>
        <TabsContent value="devices">
          <DevicesTab companyId={companyId} />
        </TabsContent>
        <TabsContent value="shipments">
          <ShipmentsTable companyId={companyId} />
        </TabsContent>
        <TabsContent value="activity">
          <ActivityTab companyId={companyId} />
        </TabsContent>
        <TabsContent value="alerts">
          <AlertsTab companyId={companyId} />
        </TabsContent>
      </Tabs>
    </>
  );
}
