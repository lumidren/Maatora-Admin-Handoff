import { Link } from "react-router";

import { PageHeader } from "@/components/parts";

/** Unknown addresses, and records that don't exist ("Company not found", P003 rule 10). */
export function NotYetPage({
  title,
  soon = false,
  backTo = "/companies",
  backLabel = "Go to Companies",
}: {
  title: string;
  soon?: boolean;
  backTo?: string;
  backLabel?: string;
}) {
  return (
    <>
      <PageHeader title={title} />
      <p className="text-sm text-muted-foreground">
        {soon ? "This page isn't ready yet." : "There's nothing at this address."}
      </p>
      <Link to={backTo} className="w-fit text-sm underline underline-offset-4">
        {backLabel}
      </Link>
    </>
  );
}
