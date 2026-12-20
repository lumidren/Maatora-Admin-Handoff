# T013 · Shipment status changes: start, complete, cancel and swap

Status: Done
Depends on: tasks/T012
Specs: P005, P006, P008, P011, P013, tdrs/T002, tdrs/T003, tdrs/T005, tdrs/T009
Owner: lumidren
Planned: 2026-12-13
Groomed: 2026-12-19

## What
Admins move a shipment through the rest of its life: start it (Planned → In Progress), complete it (In Progress → Completed), and cancel it with a reason from Draft, Planned or In Progress. While a shipment is Planned or In Progress they can swap its truck or driver. Deleting a truck or driver that's on a Planned or In Progress shipment asks first, then keeps it on the shipment marked Archived until it's swapped or the shipment is cancelled.

## Why
The second half of Shipments (`P008`), split from `tasks/T012` (`/plan-task` rule 5). In Progress shipments are what live tracking (`tasks/T009`) and the 7-day stats need, and the busy-delete rule finishes the truck and driver tasks (`P005`, `P006`), whose services already have a hook waiting for it.

## How
1. Database:
   - No new table. The `shipments` constraints from `tasks/T012` (`engineering/database.md`) already enforce actual start/end presence and order (`shipments_unstarted_has_no_actual_start`, `shipments_started_has_actual_start`, `shipments_completed_actual_end`, `shipments_actual_times_in_order`), recorded cancellations (`shipments_cancel_fields`), composite company isolation, and one open shipment per truck and driver (`shipments_one_open_per_truck`, `shipments_one_open_per_driver`).
2. Repository:
   - In `shipment_repository.py`: set `actual_start` (start) and `actual_end` (complete) to `now()`; set `cancel_reason`, `cancelled_by`, `cancelled_at` (cancel); change `truck_id` or `driver_id` (swap); all with the `version` check.
   - Add `find_open_shipment_for_truck(truck_id)` and `find_open_shipment_for_driver(driver_id)`, returning the code and status of a Planned or In Progress shipment, or nothing.
3. Validation schema:
   - `TransitionRequest`: `to` (`in_progress`, `completed`, `cancelled`, plus the Draft/Planned moves from `tasks/T012`), `version`, and `reason` (required for `cancelled`, 2–200 characters, `P008` rule 12).
   - `SwapRequest`: `truck_id` or `driver_id`, and `version`.
4. Service:
   - Allowed moves only (`P008` rule 5): Planned → In Progress; In Progress → Completed; Draft, Planned or In Progress → Cancelled. Anything else → `409 INVALID_TRANSITION`. Completed and Cancelled are final and read-only, and release the truck and driver.
   - Start is refused while the truck or driver is archived (`409 INVALID_TRANSITION`, with a message naming the archived truck or driver, `P008` rule 8).
   - Swap: only while Planned or In Progress; the new truck or driver must be the same company's, active, and not on another open shipment (`409 ALREADY_BOOKED`). In Progress allows only swaps (`P008` rule 11).
   - Wire the hooks left in `truck_service.archive_truck` (`tasks/T005`) and `driver_service.archive_driver` (`tasks/T011`): if the truck or driver is on a Planned or In Progress shipment, answer `409 CONFIRM_REQUIRED` with that shipment's code and status; with `?confirm=true`, archive it and leave it on the shipment (`P005`, `P006`, `P008` rule 9).
   - Log `shipment.status_changed` (from, to), `shipment.cancelled` (with reason) and `shipment.updated` for swaps, with `company_id` (`P013`).
5. Action / controller:
   - Extend `POST /api/v1/shipments/{id}/transition` with the new targets, and add the swap to `PATCH /api/v1/shipments/{id}` (only `truck_id` / `driver_id` allowed while In Progress).
6. UI:
   - On `ShipmentDetailPage`: "Start shipment" (Planned), "Complete shipment" (In Progress) and "Cancel shipment" buttons; cancel opens a `ConfirmDialog` with a required reason `Textarea`. After a cancel, show who cancelled, when and why.
   - An archived truck or driver shows an `Archived` badge with "Swap truck" / "Swap driver" and "Cancel shipment" actions; Start is disabled with the reason shown.
   - In the Trucks and Drivers tabs: on `409 CONFIRM_REQUIRED`, show the alert "Are you sure? The selected shipment is Planned / In Progress." naming the shipment; Yes resends with `?confirm=true`.
   - Completed and Cancelled shipments are read-only.

## Acceptance Criteria
- [x] Start a Planned shipment, then complete it: the real start and end times are saved, it becomes read-only, and its truck can be booked again (`P008`). *(Backend/API half verified in `tests/test_shipment_transitions.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Cancel a Planned or In Progress shipment with a reason: it shows Cancelled, with who, when and why; without a reason it won't cancel (`P008`). *(Backend/API half verified in `tests/test_shipment_transitions.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Delete a truck on a Planned shipment: the alert names it; Yes archives the truck, which stays on the shipment as Archived; Start is refused until it's swapped (`P005`, `P008`). *(Backend/API half verified in `tests/test_shipment_transitions.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] The same for a driver on an In Progress shipment (`P006`, `P008`). *(Backend/API half verified in `tests/test_shipment_transitions.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] On an In Progress shipment only the truck and driver can be changed; swapping to a truck already on another open shipment is refused (`P008`). *(Verified on PostgreSQL `18.6` in `tests/test_shipment_transitions.py`.)*
- [x] Completed → In Progress, or any move not in `P008` rule 5, is refused (`409 INVALID_TRANSITION`). *(Verified on PostgreSQL `18.6` in `tests/test_shipment_transitions.py`.)*
- [x] All backend and frontend checks pass. *(Backend gates pass: 75/75 pytest, ruff/mypy 0 errors; frontend gates pass on 2026-12-20: `npm ci`, `tsc`, `eslint`, `prettier`, `vitest` 62/62, `check:tokens`.)*

## Blockers
None.

## Open Questions
- 2026-12-13 · Planned as the second half of the Shipments split (see `tasks/T012`) (lumidren).
- 2026-12-13 · Cancel reason length? (2–500 vs 2–200 characters; Recommended: 2–500) → 2–200 characters (lumidren). Added to `P008` rule 12.
