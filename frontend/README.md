# Frontend

The admin panel's UI: React 19, TypeScript, Vite, Tailwind v4 and TanStack Query, with the exact versions pinned in `package.json` (`tdrs/T001`, `tdrs/T006`, `tdrs/T007`).

## Run it

1. Start the backend first (`backend/`, on port `8000`). See the main README.
2. Run `npm install`, then `npm run dev`.
3. Open http://localhost:5173.

Vite forwards `/api/v1` to `:8000`, so the session cookie stays on one origin.

**Keep port 5173.** The backend's Origin check (`FRONTEND_ORIGIN=http://localhost:5173`) refuses every save from any other port with `403 BAD_ORIGIN`.

## Checks

All of these pass:

```
npx tsc --noEmit
npx eslint .
npx prettier --check .
npx vitest run
npm run check:tokens
```

`npx vitest run` runs 62 tests. `npm run check:tokens` makes sure no raw colours or sizes are used outside `src/styles/tokens.css`.

The plate tests run the backend's own `shared/fixtures/plates.json`, the same file pytest uses.

## Where things are

The folders follow the layers in `engineering/architecture.md`:

| Folder                          | What                                                                                                                                                                                 |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `src/main.tsx`                  | Entry point. It holds the routes, the one QueryClient (no reloading on focus or reconnect) and the global 401 handler.                                                               |
| `src/api/`                      | The only code that calls the server. `client.ts` is the `fetch` wrapper with the error envelope. There is one `*.api.ts` per area, plus `types.ts`, checked against `/openapi.json`. |
| `src/schemas/`                  | Zod form schemas. They use the same limits as the backend, which still makes the final decision.                                                                                     |
| `src/pages/`, `src/components/` | Screens and their parts. `components/ui/` holds the shadcn-format base parts.                                                                                                        |
| `src/lib/format.ts`             | The P012 formats: "10 Dec 2026", 24-hour Cairo time, "5.5 °C" and "EGP 1,250.00".                                                                                                    |

## What each task built

- **tasks/T001 (frontend half):** scaffold, tokens, self-hosted Inter, `/api/v1` proxy, the API client and `check:tokens`.
- **tasks/T003 (UI half):** the sign-in page, the `/auth/me` guard, the global 401 handler and Sign out.
- **tasks/T004:**
  - the Companies list and Add company
  - the company page with 7 tabs
  - the Profile (with a 409 reload)
  - Contracts: add with a PDF, edit with an optional replacement PDF, open the PDF
  - Subscriptions (read-only)
- **tasks/T005 and tasks/T011:** the Trucks and Drivers tabs.
  - add, and edit (sends only the changed fields)
  - delete with a confirmation, plus the `CONFIRM_REQUIRED` second question
  - Show archived, and restore
- **tasks/T006:** Device stock, with three tabs (All devices, Fault devices, Purchase history).
  - record and edit purchases, with an optional receipt PDF
  - register devices up to the purchase quantity
  - edit a device, mark it Fault or repaired, archive and restore it
- **tasks/T007:** the company's Devices and Alerts tabs.
  - **Devices:** install an In stock device in a truck, remove it, or Report fault; shows the full installation history
  - **Alerts:** the Open, Resolved and All filter, Acknowledge, and an encoded link to Device stock
- **tasks/T008:** the read-only Activity log.
  - filters for admin, action, company and a date range
  - edits shown as old → new
  - no edit or delete controls anywhere
- **tasks/T009:** `LiveReadingPanel` on In Progress shipments.
  - polls every 30 seconds
  - sends `opened=true` once per visit and the `X-Requested-With: fetch` header
  - aborts the request and stops polling when you leave the page
  - shows the Offline and Out of range badges
- **tasks/T012 and tasks/T013:**
  - the shipments list (it changes only when you click Refresh)
  - create and edit, as a Draft or Planned
  - Plan (names the missing fields), Start, Complete, Cancel with a reason, and Swap
- **tasks/T014:** the Activity (7 days) tab, with stat cards, a stacked bar chart and a table for screen readers.

## Tested by hand against the real backend

Every screen was clicked through against the real backend and database, including:

- **Sign-in and session:** sign-in errors; Sign out, then Back shows no data.
- **Company records:** duplicate names and plates are refused; Arabic plates are normalised and kept in order.
- **Conflicts:** two people editing the same record get a Reload notice.
- **Shipments:** the full journey from Draft to Completed, plus cancel and swap.
- **Purchases and devices:**
  - a purchase with a future date or quantity 0 is refused
  - a duplicate Device ID is refused under its field
  - registering stops when the batch is full
- **Device lifecycle:**
  - install, which starts a subscription
  - Report fault, which ends the installation and opens an alert
  - Acknowledge records the admin and the time
  - the alert's link opens Device stock already filtered
  - Mark repaired resolves the alert
- **Live data:**
  - a reading sent by `seed/telemetry_generator.py` appears within 30 seconds with no click
  - one visit logs exactly one "live data opened" entry
  - polling stops after leaving the page
- **Layout:** no sideways scrolling at 1024 px or at 200% zoom.

## Differences from the specs

- **No `shadcn init`:** the CLI would rewrite `tokens.css` and add unpinned packages. The base parts were written by hand in shadcn's format on the pinned `radix-ui`.
- **Date inputs:** `components.md` lists the shadcn calendar, but that needs `react-day-picker`, which no TDR pins. So the forms use the browser's own date inputs.
  - The _input_ shows the browser's locale.
  - Every date _shown_ elsewhere follows P012.
