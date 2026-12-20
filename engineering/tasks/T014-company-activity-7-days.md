# T014 · Company activity: last 7 days stats

Status: Done
Depends on: tasks/T004, tasks/T005, tasks/T007, tasks/T009, tasks/T012, tasks/T013
Specs: P003, P008, P010, P011, P012, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T005, tdrs/T006
Owner: lumidren
Planned: 2026-12-13
Groomed: 2026-12-19

## What
Each company's `Activity (7 days)` tab shows four stat cards and one bar chart for the last 7 calendar days, in Cairo time. It loads when the tab opens and changes only when Refresh is clicked.

## Why
Demo item 6 on deck slide 21 (`P010`). It reads shipments, installations and readings, so it's planned after the tasks that create them: shipments (`tasks/T012`, `tasks/T013`), installations (`tasks/T007`) and readings (`tasks/T009`).

## How
1. Database:
   - No new table. `shipments_company_start_idx ON shipments (company_id, planned_start)` is already created by `tasks/T012` (`engineering/database.md`). Read-only: no new grants beyond `SELECT`.
2. Repository:
   - Add `backend/app/repositories/activity_stats_repository.py`, every query scoped to one `company_id`, the window being 7 Cairo calendar days including today (`[today − 6 days 00:00, tomorrow 00:00)` in `Africa/Cairo`, converted to UTC):
     - **Shipments by status:** the company's shipments whose `planned_start` falls in the window, counted per status and per day; Drafts without a planned start are left out (`P010` rules 1 and 3).
     - **Readings outside the limits:** readings in the window, from a device installed in the company's truck during that installation's `[device_installations.created_at, device_installations.removed_at)` interval (`removed_at IS NULL` when still active, scoped by `device_installations.company_id = :company_id`, `engineering/database.md`), during that truck's In Progress shipment (between `actual_start` and `actual_end`, or now), whose temperature is below `temp_min_c` or above `temp_max_c`.
     - **Trucks that sent data:** the company's distinct trucks with at least one reading in the window, matched through `device_installations` (`company_id = :company_id` and `recorded_at >= created_at` and `(removed_at IS NULL OR recorded_at < removed_at)`) so a moved device's readings never count for another company.
     - **Devices online or offline:** the company's currently installed devices (`device_installations.company_id = :company_id AND removed_on IS NULL`); online if the latest reading (`recorded_at >= device_installations.created_at`) is less than 4 minutes old (`DEVICE_OFFLINE_MINUTES`, `tdrs/T005`, `P010`), otherwise offline. Not limited to the window.
3. Validation schema:
   - `ActivityStatsResponse`: `window_start`, `window_end` (Cairo dates), `shipments_by_status` (5 counts), `readings_out_of_limits`, `trucks_with_data`, `devices_online`, `devices_offline`, and `daily` (7 entries, each a date with a count per status).
4. Service:
   - Add `backend/app/services/activity_stats_service.py`: company must exist (`404 NOT_FOUND`); computes the window with the Cairo time zone; always returns 7 days, with zeros where nothing happened.
5. Action / controller:
   - `GET /api/v1/companies/{company_id}/activity` (`tdrs/T003`), behind `require_admin`.
   - Add `frontend/src/api/activity.api.ts`: one query, no `refetchInterval`, no refetch on focus or reconnect; the Refresh button calls `refetch()` (`tdrs/T001`, `tdrs/T005`).
6. UI:
   - `ActivityTab` in the company page: a header "Last 7 days: 5 Dec 2026 to 11 Dec 2026" (`P012` date format) and a `RefreshButton` showing the last load time.
   - Four `StatCard`s (`engineering/design-system/components.md`), numbers in `tabular-nums`.
   - A `DailyBarChart` (Recharts): one bar per day, stacked by status in the status colours, dates on the axis, with a visually hidden table of the same numbers for screen readers (`tdrs/T006`).
   - Zeros and the line "No activity in the last 7 days" when everything is zero (`P010` rule 6); skeleton while loading; error with Retry.

## Acceptance Criteria
- [x] On 11 Dec the tab reads "Last 7 days: 5 Dec 2026 to 11 Dec 2026", with four cards and a 7-bar chart (`P010`). *(Backend Cairo window `2026-12-05..2026-12-11` + 7 daily entries verified in `tests/test_activity_stats.py`; UI rendering verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Add a shipment planned for 9 Dec: nothing changes until Refresh, even after switching windows; after Refresh the 9 Dec bar grows by one in its status colour (`P010`). *(Backend per-day status count verified in `tests/test_activity_stats.py`; UI Refresh verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] A 9 °C reading during an In Progress shipment with limits 2 to 8 °C adds one to "Readings outside the limits" (`P010`). *(Verified on PostgreSQL `18.6` in `tests/test_activity_stats.py`.)*
- [x] A device whose last reading is 5 minutes old counts as offline; one with a reading 1 minute ago counts as online (`P010`, `P011`). *(Verified on PostgreSQL `18.6` in `tests/test_activity_stats.py`.)*
- [x] A company with nothing in the window shows zeros and "No activity in the last 7 days" (`P010`). *(Backend all-zeros response verified in `tests/test_activity_stats.py`; UI empty label verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Company B's data never changes Company A's numbers (`P003`). *(Verified on PostgreSQL `18.6` in `tests/test_activity_stats.py`.)*
- [x] All backend and frontend checks pass. *(Backend gates pass: 79/79 pytest, ruff/mypy 0 errors; frontend gates pass on 2026-12-20: `npm ci`, `tsc`, `eslint`, `prettier`, `vitest` 62/62, `check:tokens`.)*

## Blockers
None.

## Open Questions
- 2026-12-13 · When does a device count as online? (reading in the last 4 minutes vs in the last hour; Recommended: 4 minutes) → Last 4 minutes, the same as the live view (lumidren). Added to `P010` rule 1.
