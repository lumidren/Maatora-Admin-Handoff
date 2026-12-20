# Components

**Status: Accepted** (13 Dec 2026, lumidren and Omar). by lumidren, 11 Dec 2026, updated 13 Dec 2026. The inventory the deck asks for (slide 15). Base parts come from shadcn/ui (T006), copied into `frontend/src/components/ui/` and styled only with [tokens](tokens.md). Dashboard parts are built from them in `frontend/src/components/`.

## Base parts

| Part | shadcn/ui source | Variants and our changes | Accessibility notes | Used by |
| --- | --- | --- | --- | --- |
| **Button** | `button` | `primary` (black), `secondary` (grey), `ghost` (text only), `destructive` (red). Sizes `sm` 32 px and `md` 40 px. `rounded-md`. | Real `<button>`; visible focus ring; icon-only buttons need an `aria-label`. | Everywhere |
| **Input** | `input` | `border` outline, `rounded-md`, 40 px tall; error state adds a `destructive` outline and message. | Always has a visible `<label>`; error text linked with `aria-describedby`. | All forms |
| **Label** | `label` | `text-sm font-medium`, sits above its field; a required field adds "(required)" in words, not a lone asterisk. | Real `<label for>` tied to its input, so clicking it focuses the field. | All forms |
| **Textarea** | `textarea` | Same frame as Input, 3 rows by default, grows with the text. | Visible `<label>`; error linked with `aria-describedby`. | Truck notes, fault notes, cancel reason |
| **Switch** | `switch` | Off `border` track, on `primary` (black) track; the label sits to its right. | Radix: `role="switch"` with `aria-checked`; Space toggles it. | "Show archived" (P005, P006, P009) |
| **Select** | `select` | Same frame as Input. Lists only valid choices (only the company's trucks, P005). | Radix: arrow keys, type to jump, Escape closes. | Shipment form, filters |
| **Date and time picker** | `calendar` + `popover` | Shows "10 Dec 2026"; time typed as 24-hour. *Our changes (21 Dec 2026):* the `popover` is the shadcn wrapper on Radix Popover (`components/ui/popover.tsx`, `rounded-lg`, `shadow-overlay`); the calendar grid is our own (`components/ui/calendar.tsx`) because shadcn's needs a package T006 doesn't list. Weeks start on Saturday; today has a `border` ring, the picked day is `primary`; days outside the allowed range are dimmed and can't be picked. `DatePicker` keeps the value as `YYYY-MM-DD` and optional fields get a Clear button; `DateTimePicker` adds a 24-hour `HH:mm` box and keeps `YYYY-MM-DDTHH:mm` (`components/DatePicker.tsx`). | Keyboard navigable calendar grid: arrows move a day or a week, Home/End the week, PageUp/PageDown a month (Shift: a year), Enter picks, Escape closes and focus returns to the button. Each day is read as "10 December 2026"; the field's label names the button and the picked date is its description. | Company and contract dates, installations, removals, faults, purchases, shipments, Activity log filters |
| **Table** | `table` | 44 px rows, `divider` lines, `muted` header, `tabular-nums` for numbers; sortable headers show an arrow. | Real `<table>` with `<th scope>`; sort state in `aria-sort`. | Every list |
| **Tabs** | `tabs` | Underline style: the active tab has a 2 px `foreground` line, others `muted-foreground`. | Radix: arrow keys move between tabs. | Company page sections (P003) |
| **Card** | `card` | Flat: `muted` background or a `divider` outline, `rounded-lg`, no shadow. | Plain region; heading inside it. | Stat cards, profile blocks |
| **Badge** | `badge` | `success`, `warning`, `destructive`, `neutral`: subtle background with dark text, `rounded-sm`, sentence case. | Status is written as a word, never shown by colour alone. | Statuses, Active or Inactive |
| **Dialog** | `dialog`, `alert-dialog` | `rounded-lg`, `shadow-overlay`. Alert dialog for Delete, Cancel and Report fault names the record. | Focus trapped inside; Escape closes; focus returns to the button that opened it. | Forms, confirmations |
| **Toast** | `sonner` | Black background, white text, bottom right, 4 seconds; errors stay until closed. | Announced politely to screen readers. | After saves and errors |
| **Skeleton** | `skeleton` | `muted` blocks shaped like the content. | Hidden from screen readers; the region is marked busy. | Loading states |
| **Chart** | `chart` (Recharts) | Bar chart in `chart-1`; grid lines `divider`; no 3D, no gradients. | A visually hidden table repeats the numbers for screen readers. | 7-day activity (P010) |
| **Dropdown menu** | `dropdown-menu` | Row actions (Edit, Delete) behind a "More" button. | Radix: full keyboard support. | Table rows |
| **Tooltip** | `tooltip` | Short hints only, never the only place for important text. | Opens on focus as well as hover. | Icon buttons |

## Layout shell

- **Navigation column:** the Maatora name at the top, then the four places from P001: Companies, Shipments, Device stock and Activity log, and the signed-in admin's full name with Sign out at the bottom. Alerts is not here: it's the 7th tab inside each company (P014). The current page is marked by weight and a `muted` background, not by colour.
- **Page header:** title on the left, primary action on the right.
- **Company page:** the company name and its Active or Inactive badge, then the section tabs from P003: Profile & Contract, Trucks, Drivers, Devices, Shipments, Activity (7 days), plus Alerts for devices in Fault (P014).

## Dashboard parts

| Part | Built from | What it does | PRD |
| --- | --- | --- | --- |
| **StatCard** | Card | One number in `text-2xl tabular-nums`, its label and the 7-day range. | P010 |
| **DailyBarChart** | Chart | Seven bars, one per day, dates on the axis. | P010 |
| **LiveReadingPanel** | Card + Badge | Inside an In Progress shipment: location (latitude and longitude), temperature, device status, reading time and warnings, with a badge: in range (success), out of range (destructive), offline (warning). Refreshes every 30 seconds without moving the layout. | P008, P011 |
| **RefreshButton** | Button + icon | On shipment lists and the 7-day stats: loads the latest data on click, shows a spinner while loading and the time of the last load. | P008, P010, P011 |
| **StatusBadge** | Badge | Shipment status (Draft, Planned, In Progress, Completed, Cancelled), device status (In stock, Installed, Fault, Archived) and the Archived badge on a shipment's truck or driver. | P007, P008, P009 |
| **ConfirmDialog** | Alert dialog | "Are you sure? The selected shipment is Planned / In Progress.", "Cancel shipment S-101?" or "Report fault on MT-0043?" with the consequence in one line. | P005, P006, P007, P008 |
| **EmptyState** | Text + Button | One line and, when possible, the action to fix it. | All lists, P010 |
| **ConflictMessage** | Inline error | Shows the API's 409 message under the field that caused it (truck already booked, device already installed). | P005, P006, P007, P008 |
| **AlertRow** | Table row + Badge + Button | One Fault alert: Device ID, truck plate, date, fault note and a link to the device in stock; an Acknowledge button that then shows who and when; a Resolved badge once the device is repaired or archived. | P014 |
| **ActivityRow** | Table row | Who (full name), what, which record, when; an edit shows the old and new value. Read-only. | P013 |
