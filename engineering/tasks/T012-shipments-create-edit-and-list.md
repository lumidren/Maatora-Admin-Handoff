# T012 · Shipments: create, edit and list (Draft and Planned)

Status: Blocked
Depends on: tasks/T002, tasks/T003, tasks/T004, tasks/T005, tasks/T011
Specs: P001, P003, P005, P006, P008, P012, P013, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T004, tdrs/T005, tdrs/T006, tdrs/T007, tdrs/T009
Owner: lumidren
Planned: 2026-12-13

## What
Admins create shipments, either as a Draft with or without a company, or straight as Planned for an Active company with its own truck and driver; edit them while Draft or Planned; move them between Draft and Planned; and see them in two lists (all shipments, and each company's Shipments tab) that change only when Refresh is clicked. Opening a shipment shows its details. Starting, completing, cancelling and swapping are `tasks/T013`.

## Why
Creating a shipment, assigned to a company or kept as a temporary draft, is demo item 3 on deck slide 21 (`P008`). It's the first half of Shipments, split from `tasks/T013` because together they'd be more than a day (`/plan-task` rule 5). The double-booking rule lives here, so it's tested before anything starts moving.

## How
1. Database:
   - Waits for the owner's database schema, which hasn't been handed over yet (`engineering/database.md`). When it arrives, run `/groom-task` on this task to write this step from his schema.
2. Repository:
   - Add `backend/app/models/shipment.py` and `backend/app/repositories/shipment_repository.py`:
     - List all shipments (`/api/v1/shipments`, including Drafts without a company) and one company's shipments, filtered by `status`, searched (`max_length=100`, `escape_ilike()`) by code, company name, truck plate (with `normalize_plate()`) or driver name, ordered newest first, `created_at DESC, id DESC` (`P008` rule 13), paginated.
     - Get by id with its company, truck and driver (including their archived state); create; update with `version` check.
     - Translate `UniqueViolation` on the two open-shipment indexes to `409 ALREADY_BOOKED` (naming the truck or driver), and `CheckViolation` / composite-key violations to `422`.
   - Update `company_repository.py` so the directory's active shipment count is real (`P003`).
3. Validation schema:
   - Add `backend/app/schemas/shipment_schemas.py` (`extra="forbid"`, trimmed): `ShipmentCreate` and `ShipmentUpdate` (partial, `version` required) with `company_id`, `truck_id`, `driver_id`, `origin`, `destination` (2–100), `temp_min_c`, `temp_max_c` (−40 to 40, one decimal, minimum not above maximum), `planned_start`, `planned_end` (time-zone aware, end after start); `ShipmentResponse` with code, status, company, truck (plate, archived flag), driver (name, archived flag), all fields, and `device_id` of the truck's open installation or `null` ("No device installed", `P008` rule 10).
   - Add `frontend/src/schemas/shipment.schema.ts` (Zod) with the same rules.
4. Service:
   - Add `backend/app/services/shipment_service.py`:
     - Create as Draft (company optional) or as Planned (every Planned field required, `P008` rule 3).
     - A Draft without a company can't have a truck or driver; changing the company clears the truck and driver (`P008` rule 2).
     - A Draft may use an Inactive company and returns a warning flag; moving to Planned needs an Active company (`P008` rules 2–3).
     - The truck and driver must belong to the shipment's company and not be archived when chosen.
     - Edit everything while Draft or Planned; any other status → `409 INVALID_TRANSITION` (`P008` rule 11; swaps on In Progress are `tasks/T013`).
     - Transitions in this task only: Draft → Planned and Planned → Draft, through `POST /api/v1/shipments/{id}/transition` (`tdrs/T003`). Other targets return `409 INVALID_TRANSITION` until `tasks/T013` adds them.
     - Log `shipment.created`, `shipment.updated` (old and new values) and `shipment.status_changed` in the same transaction, with `company_id` (`P013`).
5. Action / controller:
   - Add `backend/app/actions/shipment_actions.py` (behind `require_admin`): `GET /api/v1/shipments`, `GET /api/v1/companies/{company_id}/shipments`, `POST /api/v1/shipments`, `GET /api/v1/shipments/{id}`, `PATCH /api/v1/shipments/{id}` (carries `version`), `POST /api/v1/shipments/{id}/transition`. Every command checks the company of the truck and driver in the service (`tdrs/T003`).
   - Add `frontend/src/api/shipments.api.ts` (no refetch on focus or reconnect, `tdrs/T001`).
6. UI:
   - `ShipmentsPage` (top menu) and the company's `Shipments` tab: a table of code, company (or "No company"), truck plate (in `<bdi dir="rtl" lang="ar">`), driver, route, status badge and planned times; a status filter, a search box and a `RefreshButton`; the list changes only on Refresh (`P008` rule 9, `P011`).
   - A create / edit form in a `Dialog`: company `Select` (Inactive companies marked, with a warning on save); truck and driver `Select`s offering only that company's active trucks and drivers, disabled until a company is chosen; route, limits and planned times (dates like "10 Dec 2026", 24-hour Cairo time, `P012`). Two buttons: "Save as draft" and "Save as planned" (the primary action). `409 ALREADY_BOOKED` shows under the truck or driver field ("This truck is already on shipment S-101 (Planned). Choose another truck.").
   - `ShipmentDetailPage`: all fields, "No device installed" when the truck has none, and a "Back to draft" / "Plan" action. The live panel is `tasks/T009`'s.
   - Empty state, skeleton loading, full keyboard use, token-only styling.

## Acceptance Criteria
- [ ] Save a Draft with no company, truck or driver: it gets code S-101 and shows as Draft. Saving it as Planned with fields missing is refused, with the reason under each field (`P008`).
- [ ] A Draft with an Inactive company saves with a warning, and can't become Planned (`P008`).
- [ ] Choosing Company A offers only Company A's active trucks and drivers; changing the company clears them (`P008`).
- [ ] Two admins save the same truck on two Planned shipments at the same moment: one succeeds, the other shows "already on shipment …" (`P008`, deck slide 20).
- [ ] −41 °C, 2.55 °C, minimum above maximum, end before start, or a one-letter origin won't save (`P008`).
- [ ] Both lists ignore database changes until Refresh, even after switching windows; the company tab shows only that company's shipments (`P008`, `P011`).
- [ ] A shipment whose truck has no device shows "No device installed" and can still be Planned (`P008`).
- [ ] All backend and frontend checks pass.

## Blockers
- The owner's database schema hasn't been handed over yet (`engineering/database.md`); this task's Database step is written from it once it arrives.

## Open Questions
- 2026-12-13 · Split Shipments into two tasks? (two vs one; Recommended: two) → Two: this task (create, edit, list) and `tasks/T013` (status changes) (lumidren).
- 2026-12-13 · Shipment code format? (S- plus a running number from 101 vs S- plus year and number; Recommended: from 101) → S-101, S-102 … never reused (lumidren). Added to `P008` rule 12.
- 2026-12-13 · Temperature limit range? (−40 to +40 °C, one decimal vs −30 to +30 °C, whole degrees; Recommended: −40 to +40) → −40 to +40 °C, one decimal (lumidren). Added to `P008` rule 12.
- 2026-12-13 · List order? (newest first vs soonest planned start first; Recommended: newest first) → Newest first (lumidren). Added to `P008` rule 13.
- 2026-12-13 · Route limits? (2–100 characters free text vs a fixed city list; Recommended: free text) → 2–100 characters each, any language (lumidren). Added to `P008` rule 12.
- 2026-12-13 · Database step removed until the owner hands over his database schema (lumidren). Re-plan it with `/groom-task` when the schema arrives.
