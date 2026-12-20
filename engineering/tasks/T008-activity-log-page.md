# T008 · Activity log API and Activity log page

Status: Done
Depends on: tasks/T002, tasks/T003, tasks/T004
Specs: P001, P003, P012, P013, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T004, tdrs/T006, tdrs/T007, tdrs/T008, tdrs/T009
Owner: Omar
Planned: 2026-12-12
Groomed: 2026-12-19

## What
Expose the read-only `GET /api/v1/activity-log` endpoint (newest first, paginated 25/page, filterable by admin, action, company, and date range, returning dropdown `filter_options` for admins, actions, and companies) and build the **Activity log** page (4th top-level menu item) where signed-in admins inspect every recorded action and edit diff with zero edit or delete controls.

## Why
`tasks/T002` built the immutable, hash-chained `activity_log` database foundation and writer, and `tasks/T003`–`tasks/T007` write entries on every mutation and sign-in event. `P013` rule 7 and `tdrs/T009` require an authenticated, strictly read-only **Activity log** page with filters so admins (and the Phase 2 demo) can audit sign-ins, failed sign-ins, edits (with old/new field values), installs, status changes, and live-data openings directly in the UI.

## How
1. Database:
   - `N/A — activity_log table, constraints (activity_log_prev_hash_key, activity_log_admin_fk, activity_log_company_fk), indexes (activity_log_occurred_at_idx, activity_log_admin_idx, activity_log_company_idx, activity_log_action_idx), maatora_app SELECT/INSERT grants, and activity_log_immutable trigger are already created by tasks/T002, tasks/T003, and tasks/T004.`
2. Repository:
   - Extend `backend/app/repositories/activity_repository.py`:
     - Add read-only paginated query (`ORDER BY occurred_at DESC, id DESC`, `page_size` default `25`, capped at `100`) left-joining `admin_users.full_name` (nullable for unknown-email failed sign-ins and CLI/cleanup entries) and `companies.name` (nullable), supporting optional filters: `admin_id`, `action`, `company_id`, `from_ts` (`occurred_at >= :from_ts`), and `to_ts` (inclusive `occurred_at <= :to_ts` for explicit timestamps, or half-open `occurred_at < :to_exclusive_ts` for `YYYY-MM-DD` Cairo dates).
     - Add read-only filter-option lookup returning `admins` (`[{id, full_name}]` ordered by `lower(full_name) ASC, id ASC`, never exposing email or `password_hash`), `companies` (`[{id, name}]` ordered by `lower(name) ASC, id ASC` so companies #26+ are never truncated by `GET /api/v1/companies` pagination), and distinct `actions` (`ORDER BY action ASC`) so every filter dropdown populates completely without an admin management API (`tdrs/T004`).
     - Never expose any `UPDATE` or `DELETE` method on `activity_log`.
3. Validation schema:
   - Extend `backend/app/schemas/activity_schemas.py`:
     - `ActivityLogQuery` (`admin_id: int | None`, `action: str | None` with `max_length=100`, `company_id: int | None`, `from_param` / `to_param` bound via `Query(alias="from")` / `Field(alias="from")` & `alias="to"` accepting ISO-8601 `AwareDatetime` or `YYYY-MM-DD` dates interpreted in `'Africa/Cairo'` using start-of-day `00:00:00` and half-open `< (to_date + 1 day) 00:00:00` to avoid microsecond and April DST midnight edge cases, `page` `1..100_000`, `page_size` `1..100` default `25`; refuses `from > to` with `422 VALIDATION_FAILED`).
     - `ActivityLogItem` (`id`, `occurred_at`, `admin_id`, `admin_name`, `action`, `record_type`, `record_id`, `company_id`, `company_name`, `details` — never containing forbidden secret keys `password`/`password_hash`/`token`/`jti`, enforced in `tasks/T002`).
     - `ActivityLogListResponse` preserving the standard `tdrs/T003` pagination fields (`items`, `total`, `page`, `page_size`) plus `filter_options: { admins: [{id, full_name}], companies: [{id, name}], actions: list[str] }`.
   - Add matching Zod filter schema in `frontend/src/schemas/activity.schema.ts` (validating date range `from <= to`).
4. Service:
   - Extend `backend/app/services/activity_service.py`:
     - Add `list_activity_log(query)` applying Cairo-date boundary conversion, verifying `from <= to`, fetching paginated entries + `filter_options`, and returning `ActivityLogListResponse`. Reading the Activity log never writes a new `activity_log` entry and never mutates any table.
5. Action / controller:
   - Add `backend/app/actions/activity_actions.py`:
     - `GET /api/v1/activity-log` (`?admin_id=`, `?action=`, `?company_id=`, `?from=`, `?to=`, `?page=1&page_size=25`), protected by `require_admin` (`Cache-Control: no-store`, refreshes sliding cookie per `tdrs/T004`). Mount **only** `GET` — no `POST`, `PATCH`, or `DELETE` endpoints exist.
   - Add `frontend/src/api/activity.api.ts` (typed client + TanStack Query hook using global `refetchOnWindowFocus: false` / `refetchOnReconnect: false` settings).
6. UI:
   - Build `frontend/src/pages/ActivityLogPage.tsx` mounted on `/activity-log` (`Activity log`, 4th item in the top navigation column, `P001`, `P003`, `P013`) using shadcn/ui parts from `engineering/design-system/components.md` (`Table`, `ActivityRow`, `Select`, `Date and time picker`, `Button`, `RefreshButton`, `Skeleton`, `EmptyState`, `Badge`):
     - Filter toolbar: Admin `<Select>` (from `filter_options.admins`), Action `<Select>` (from `filter_options.actions`), Company `<Select>` (from `filter_options.companies`, so companies #26+ are always selectable), From/To date pickers, `Clear filters`, and manual `RefreshButton`.
     - Read-only paginated table (25/page, newest first): Time (`"10 Dec 2026, 14:05"` in 24-hour Cairo time, `tabular-nums`, `P012`), Admin (`admin_name`, or `"System"` / `"Unknown"` when null), Action badge/label, Record (`record_type` + `record_id`), Company (`company_name` or `"—"`), and Details (rendering `{field: {old, new}}` diffs clearly for edits, rendering plate values inside `<bdi dir="rtl" lang="ar">`, and showing typed email for `auth.sign_in_failed` or reason for `shipment.cancelled`).
     - Zero edit, delete, or archive controls anywhere on the page (`P013` AC #5).
     - Skeleton loading rows, empty state (`"No activity entries match your filters"`), error state with Retry, keyboard navigation, token-only styling (`npm run check:tokens`), and `1024 px` / `200%` zoom compliance (`P012`).

## Acceptance Criteria
- [x] Signing in, editing a company profile (`tasks/T004`), and signing out (plus editing a truck's plate once `tasks/T005` lands and opening live data once `tasks/T009` lands) appear on the Activity log page in newest-first order, with edit entries showing both old and new field values (`P013` AC #1 & AC #2). *(Backend/API half verified in `tests/test_activity_log_api.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] A failed sign-in (known or unknown email) appears as one `auth.sign_in_failed` entry showing the email that was typed (`P013` AC #3). *(Backend/API half verified in `tests/test_activity_log_api.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Filtering by Admin, Action, Company (including a 26th company), or a Cairo date range narrows results accurately; `Clear filters` restores the full paginated list (`25` per page) (`P013` AC #4 & rule 7). *(Backend/API half verified in `tests/test_activity_log_api.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] There are no edit or delete buttons in the UI, and `POST`/`PATCH`/`DELETE` requests to `/api/v1/activity-log` are refused (`405`), while `maatora_app` remains blocked by DB role + trigger (`P013` AC #5, `tdrs/T009`). *(Backend/API `405` + DB role/trigger verified in `tests/test_activity_log_api.py` & `tests/test_activity_log.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] All backend (`ruff`, `mypy`, `pytest` on `maatora_test`) and frontend (`tsc`, `eslint`, `prettier`, `vitest`, `check:tokens`) gates pass. *(Backend gates pass: 48/48 pytest, ruff/mypy 0 errors; frontend gates pass on 2026-12-20: `npm ci`, `tsc`, `eslint`, `prettier`, `vitest` 62/62, `check:tokens`.)*

## Blockers
None.

## Open Questions
- 2026-12-12 · How should the Activity log page populate its Admin/Company filter dropdowns without an admin management API (`tdrs/T004`) or paginated company truncation? (Return `filter_options: {admins, companies, actions}` alongside `{items, total, page, page_size}` on `GET /api/v1/activity-log` vs add a separate `/activity-log/filters` route vs free-text input; Recommended: `filter_options` on `GET /api/v1/activity-log`) → Return `filter_options: {admins: [{id, full_name}], companies: [{id, name}], actions: [...]}` alongside `{items, total, page, page_size}` on `GET /api/v1/activity-log`.
