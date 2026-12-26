// components.md Dialog: when a dialog closes, focus goes back to what opened it.
// Radix does this only for a dialog opened by its own Trigger. Ours are opened from state (a page
// button or a row menu), so we remember the opener ourselves.
import { useRef } from "react";

/** A row menu closes as its dialog opens, so its "More" button stands in for the menu item. */
function openerOf(el: Element | null): HTMLElement | null {
  const menu = el?.closest("[role=menu]");
  const opener = menu ? document.getElementById(menu.getAttribute("aria-labelledby") ?? "") : el;
  return opener instanceof HTMLElement ? opener : null;
}

export function useReturnFocus() {
  const opener = useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      opener.current = openerOf(document.activeElement);
    },
    onCloseAutoFocus: (event: Event) => {
      // After a delete, the opener's row is gone; then there is nothing to go back to.
      if (!opener.current?.isConnected) return;
      event.preventDefault();
      opener.current.focus();
    },
  };
}
