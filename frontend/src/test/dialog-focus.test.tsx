// components.md Dialog: closing a dialog puts focus back on what opened it.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { ConfirmDialog } from "@/components/parts";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

function FormExample() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Create shipment</button>
      {open ? (
        <Dialog open onOpenChange={setOpen}>
          <DialogContent>
            <DialogTitle>Create shipment</DialogTitle>
            <DialogDescription>Example</DialogDescription>
          </DialogContent>
        </Dialog>
      ) : null}
    </>
  );
}

function RowMenuExample() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger>More</DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem onSelect={() => setOpen(true)}>Delete</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {open ? (
        <ConfirmDialog
          open
          onOpenChange={setOpen}
          title="Delete truck?"
          description="Example"
          confirmLabel="Delete truck"
          onConfirm={() => {}}
        />
      ) : null}
    </>
  );
}

describe("focus after a dialog closes", () => {
  it("goes back to the button that opened a form", async () => {
    render(<FormExample />);
    const button = screen.getByRole("button", { name: "Create shipment" });
    button.focus();
    fireEvent.click(button);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    await waitFor(() => expect(button).toHaveFocus());
  });

  it("goes back to the row's More button after a confirmation opened from its menu", async () => {
    render(<RowMenuExample />);
    const more = screen.getByRole("button", { name: "More" });
    more.focus();
    fireEvent.keyDown(more, { key: "Enter" });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    fireEvent.click(await screen.findByRole("button", { name: "Keep it" }));
    await waitFor(() => expect(more).toHaveFocus());
  });
});
