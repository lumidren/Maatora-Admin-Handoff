# Usage

**Status: Accepted** (13 Dec 2026, lumidren and Omar). by lumidren, 11 Dec 2026, updated 13 Dec 2026. How to use the [tokens](tokens.md) and [components](components.md). Every person and every agent follows these rules.

## Hard rules

1. **No raw values in components.** Use token classes (`bg-background`, `text-muted-foreground`, `rounded-md`, `p-4`), never `#hex`, `rgb()`, `px` values or arbitrary classes like `bg-[#123456]` or `w-[37px]`. The three layout sizes are used through Tailwind's variable shorthand, for example `w-(--layout-sidebar)`, `max-w-(--layout-content-max)` and `h-(--layout-table-row)`; that is allowed because it still points at a token. A check (`npm run check:tokens`, built in `tasks/T001`) searches `frontend/src` for raw values and fails.
2. **Colour means status.** Green, amber and red appear only for status: in range or active, warning or waiting, out of range or Fault or destructive. Never for decoration, never for a heading.
3. **One primary action per screen.** The main action (Save, Create shipment) uses `primary` (black). Everything else is `secondary` or a plain text button.
4. **Destructive actions confirm.** Delete, Cancel and Report fault use `destructive` and always open a confirmation dialog that names the record ("Delete truck ABC 1234?").
5. **Flat surfaces.** Cards and tables have no shadow: a `divider` line or a `muted` block separates them. `shadow-overlay` is only for dialogs, menus and toasts. No gradients, glass, glows or pulsing.
6. **Focus is always visible.** Never remove the focus outline. Every interactive element shows the `ring` colour when reached by keyboard.
7. **Use the shadcn/ui parts.** Do not build a new button, dialog, select or table if [components.md](components.md) has one. A new part is added to components.md first.

## Text

- Sentence case everywhere: "Create shipment", not "CREATE SHIPMENT" or "Create Shipment". No small uppercase labels above titles.
- Page title `text-xl font-bold tracking-tight`; section title `text-lg font-bold`; body and tables `text-sm`; captions and times `text-xs text-muted-foreground`.
- Truck plates are Arabic text inside the English layout (P005, P012): always render a plate inside `<bdi dir="rtl" lang="ar">`, so its letters and digits keep their order, with the system Arabic font as fallback (T006).
- Numbers in tables and stat cards use tabular figures (`tabular-nums`) so columns line up.
- Formats (P012): dates "10 Dec 2026", times 24-hour Cairo time "14:05", temperature "5.5 °C", money "EGP 1,250.00".
- Plain words in messages: say what happened and what to do. "This truck is already on shipment S-101 (Planned). Choose another truck."

## Layout

- App shell: a fixed navigation column (`w-(--layout-sidebar)`, 240 px) on the left with the four top places (P001), and the page on the right, up to `max-w-(--layout-content-max)`.
- Page structure: title row (title on the left, the primary action on the right), then content. Company pages show their sections as tabs under the company name (P003).
- Spacing: `gap-2` (8 px) inside controls, `gap-4` (16 px) between fields, `gap-6` (24 px) between sections, `p-6` page padding.
- Tables: rows of `h-(--layout-table-row)` (44 px) with `divider` lines, header row on `muted`.
- Works from 1024 px wide and at 200% zoom (P012): tables scroll sideways inside their own box, never the whole page.

## States every list and page needs

- **Loading:** grey skeleton rows in the shape of the content, never a spinner alone.
- **Empty:** one line saying what is missing and, when possible, the action to add it ("No trucks yet. Add truck").
- **Error:** what went wrong in plain words and a Retry button.
- **Live (P011, inside an In Progress shipment):** the reading's time is always shown next to the value, so a stale reading is visible. Problems here are called **warnings** (out of limits, Offline after 4 minutes, a device warning), never "alerts", so they aren't confused with the company Alerts tab (P014). Offline uses `warning`, out of limits uses `destructive`.

## Motion

Only to show change: hover and press (`--duration-fast`), dialogs and toasts appearing (`--duration-base`). Turned off when the system asks for reduced motion.
