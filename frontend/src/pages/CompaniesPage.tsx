// tasks/T004 · P003: the company directory. Active first, then A–Z; 25 per page; search by name,
// contact or contract signatory; All / Active / Inactive; no delete anywhere.
import { PlusIcon, SearchIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { type CompanyQuery, useCompanies } from "@/api/companies.api";
import { CompanyFormDialog } from "@/components/CompanyFormDialog";
import {
  ActiveBadge,
  EmptyState,
  ErrorState,
  PageHeader,
  Pagination,
  SkeletonRows,
} from "@/components/parts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDate } from "@/lib/format";

const START: CompanyQuery = { search: "", status: "all", page: 1 };

export function CompaniesPage() {
  const [q, setQ] = useState<CompanyQuery>(START);
  const [typed, setTyped] = useState("");
  const [adding, setAdding] = useState(false);
  const companies = useCompanies(q);
  const filtered = q.search !== "" || q.status !== "all";

  return (
    <>
      <PageHeader
        title="Companies"
        action={
          <Button variant="primary" onClick={() => setAdding(true)}>
            <PlusIcon aria-hidden="true" />
            Add company
          </Button>
        }
      />

      <form
        role="search"
        className="flex flex-wrap items-end gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          setQ({ ...q, search: typed.trim(), page: 1 });
        }}
      >
        <div className="flex min-w-48 flex-1 items-center gap-2">
          <Input
            aria-label="Search by company, contact or contract signatory"
            placeholder="Search by company, contact or signatory"
            value={typed}
            maxLength={100}
            onChange={(e) => setTyped(e.target.value)}
          />
          <Button type="submit" aria-label="Search">
            <SearchIcon aria-hidden="true" />
          </Button>
        </div>
        <Select
          value={q.status}
          onValueChange={(v) => setQ({ ...q, status: v as CompanyQuery["status"], page: 1 })}
        >
          <SelectTrigger className="w-40" aria-label="Status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            <SelectItem value="active">Active</SelectItem>
            <SelectItem value="inactive">Inactive</SelectItem>
          </SelectContent>
        </Select>
        {filtered ? (
          <Button
            variant="ghost"
            onClick={() => {
              setTyped("");
              setQ(START);
            }}
          >
            Clear filters
          </Button>
        ) : null}
      </form>

      {companies.isError ? (
        <ErrorState message="Couldn't load the companies." onRetry={() => companies.refetch()} />
      ) : companies.data && companies.data.total === 0 ? (
        <EmptyState
          message={filtered ? "No companies match your search" : "No companies yet."}
          action={
            filtered ? null : (
              <Button
                className="w-fit bg-background hover:bg-divider"
                onClick={() => setAdding(true)}
              >
                Add company
              </Button>
            )
          }
        />
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Company</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Contract signed</TableHead>
                <TableHead>Contract starts</TableHead>
                <TableHead>Contact</TableHead>
                <TableHead className="text-right">Trucks</TableHead>
                <TableHead className="text-right">Drivers</TableHead>
                <TableHead className="text-right">Devices</TableHead>
                <TableHead className="text-right">Active shipments</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody aria-busy={companies.isFetching}>
              {companies.isPending ? (
                <SkeletonRows cols={9} />
              ) : (
                companies.data.items.map((c) => (
                  <TableRow key={c.id}>
                    <TableCell>
                      <Link
                        to={`/companies/${c.id}`}
                        className="font-medium underline-offset-4 hover:underline"
                      >
                        {c.name}
                      </Link>
                    </TableCell>
                    <TableCell>
                      <ActiveBadge active={c.is_active} />
                    </TableCell>
                    <TableCell>{formatDate(c.contract_signed_on)}</TableCell>
                    <TableCell>{formatDate(c.contract_starts_on)}</TableCell>
                    <TableCell className="whitespace-normal">{c.contact_name}</TableCell>
                    <TableCell className="text-right tabular-nums">{c.trucks_count}</TableCell>
                    <TableCell className="text-right tabular-nums">{c.drivers_count}</TableCell>
                    <TableCell className="text-right tabular-nums">{c.devices_count}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {c.active_shipments_count}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {companies.data ? (
            <Pagination
              page={companies.data.page}
              pageSize={companies.data.page_size}
              total={companies.data.total}
              onPage={(page) => setQ({ ...q, page })}
            />
          ) : null}
        </>
      )}

      <CompanyFormDialog open={adding} onOpenChange={setAdding} />
    </>
  );
}
