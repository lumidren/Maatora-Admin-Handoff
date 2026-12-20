// tasks/T012: the top-menu Shipments page.
import { PlusIcon } from "lucide-react";
import { useState } from "react";

import { PageHeader } from "@/components/parts";
import { ShipmentFormDialog } from "@/components/ShipmentFormDialog";
import { ShipmentsTable } from "@/components/ShipmentsTable";
import { Button } from "@/components/ui/button";

export function ShipmentsPage() {
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader
        title="Shipments"
        action={
          <Button variant="primary" onClick={() => setCreating(true)}>
            <PlusIcon aria-hidden="true" />
            Create shipment
          </Button>
        }
      />
      <ShipmentsTable />
      {creating ? <ShipmentFormDialog shipment={null} onClose={() => setCreating(false)} /> : null}
    </>
  );
}
