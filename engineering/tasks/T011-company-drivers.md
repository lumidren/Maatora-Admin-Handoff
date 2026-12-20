# T011 · Company drivers: add, edit, archive, and restore

Status: Done
Depends on: tasks/T002, tasks/T003, tasks/T004
Specs: P001, P003, P006, P012, P013, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T004, tdrs/T006, tdrs/T007, tdrs/T008, tdrs/T009
Owner: lumidren
Planned: 2026-12-13
Groomed: 2026-12-19

## What
Build per-company driver management inside each company's `Drivers` tab: add, edit (with optimistic `version` locking), archive (soft delete with a confirmation dialog), a "Show archived" switch, and restore. Phones are stored in international (E.164) form, default `+20`, and are unique among a company's active drivers; the same person can be a driver in two companies as two records.

## Why
Drivers are the second fleet resource in every company tab (`P006`) and a direct prerequisite for Shipments (`P008`): a shipment can't become Planned without a driver of its own company. Planning it now unblocks the Shipments task and Omar's `tasks/T009` (live data) and `tasks/T010` (seed), which were Blocked until Drivers and Shipments had task numbers. It mirrors `tasks/T005` (trucks) on purpose, because `P006` rule 4 says drivers work the same as trucks.

## How
1. Database:
   - Add an Alembic migration creating `drivers` exactly as specified in `engineering/database.md`:
     - `id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY`
     - `company_id bigint NOT NULL REFERENCES companies(id) ON DELETE RESTRICT`
     - `full_name text NOT NULL CHECK (char_length(full_name) BETWEEN 2 AND 60)`
     - `phone text NOT NULL CHECK (phone ~ '^\+[1-9][0-9]{1,14}$')` (E.164, for example `+201001234567`)
     - `archived_at timestamptz NULL`, `archived_by bigint NULL REFERENCES admin_users(id) ON DELETE RESTRICT`
     - `version integer NOT NULL DEFAULT 1 CHECK (version >= 1)`, `created_at timestamptz NOT NULL DEFAULT now()`, `updated_at timestamptz NOT NULL DEFAULT now()`
   - Add `CONSTRAINT drivers_archived_pair CHECK ((archived_at IS NULL) = (archived_by IS NULL))`, `CONSTRAINT drivers_company_id_id_key UNIQUE (company_id, id)` (for the composite shipment foreign key in `engineering/database.md`), the partial unique index `drivers_phone_active_key ON drivers (company_id, phone) WHERE archived_at IS NULL` (`P006` rule 2, `tdrs/T002`), index `drivers_company_name_idx ON drivers (company_id, lower(full_name))`, and run `GRANT SELECT, INSERT, UPDATE, DELETE ON drivers TO maatora_app;` (`DELETE` is needed by the 90-day clean-up, `tdrs/T009`).
2. Repository:
   - Add `backend/app/models/driver.py`.
   - Add `backend/app/repositories/driver_repository.py`:
     - List drivers scoped strictly to `company_id`, hiding archived ones unless `show_archived=true`, ordered `lower(full_name) ASC, id ASC` (`P006` rule 7), paginated `{items, total, page, page_size}`. `?search=` (`max_length=100`, patterns built with `escape_ilike()` and `ESCAPE '\\'` from `tasks/T001`) matches part of `full_name`, or part of `phone` after stripping spaces, dashes and a leading `+20` or `0` from the search text, so `100 123`, `0100123` and `+20100` all find `+201001234567`.
     - Get by `(company_id, driver_id)`; create; update with `version` check (`version + 1`, `updated_at = now()`); archive (`archived_at = now()`, `archived_by`, `version + 1`); restore (clear both, `version + 1`). Translate `UniqueViolation` on `drivers_phone_active_key` to domain `ALREADY_EXISTS` on create, update and restore. Only `session.flush()` inside `try/except IntegrityError`.
   - Update `company_repository.py` so the Companies directory shows each company's real active driver count (`P003`).
   - Register the 90-day unused-driver purge in `cleanup_repository.py` (`archived_at < now() - interval '90 days'`, with the `NOT EXISTS` shipment guard added when the Shipments task creates `shipments`), logging `driver.removed_for_good` with its `company_id` from `DELETE ... RETURNING`.
3. Validation schema:
   - Add `backend/app/schemas/driver_schemas.py` (`extra="forbid"`, `str_strip_whitespace=True`): `DriverCreate` (`full_name` 2–60 characters after trimming; `phone` parsed with `phonenumbers==9.0.45`, default region `EG`, must be a valid number, saved as E.164), `DriverUpdate` (partial, `version` required), `DriverResponse` (`id`, `company_id`, `full_name`, `phone`, `archived_at`, `version`).
   - Add `frontend/src/schemas/driver.schema.ts` (Zod `4.6.7`): the same name length, and a light phone check (digits, spaces, `+`, `-`, 8–20 characters). The backend decides whether a phone is valid and converts it (`tdrs/T007`); its `422` message is shown under the phone field.
4. Service:
   - Add `backend/app/services/driver_service.py`:
     - Company must exist (`404 NOT_FOUND`); a driver's `company_id` never changes (`P006` rule 4, like `P005`).
     - `create_driver`, `update_driver` (stale `version` → `409 EDIT_CONFLICT`; editing an archived driver → `409 INVALID_TRANSITION`), `archive_driver` (already archived → `409 INVALID_TRANSITION`; includes the service hook for `409 CONFIRM_REQUIRED` / `?confirm=true` that the Shipments task wires up when a driver is on a Planned or In Progress shipment, `P006` rule 4, `P008`), and `restore_driver` (already active → `409 INVALID_TRANSITION`; another active driver in the same company now has the phone → `409 ALREADY_EXISTS`, `P006` rule 5).
     - Write `driver.created`, `driver.updated` (old and new value of each changed field), `driver.archived` and `driver.restored` to `activity_log` in the same transaction, passing `company_id` explicitly (`P013`, `tdrs/T009`).
5. Action / controller:
   - Add `backend/app/actions/driver_actions.py` (every route behind `require_admin`, `tdrs/T004`):
     - `GET /api/v1/companies/{company_id}/drivers` (`?search=`, `?show_archived=false`, `?page=1&page_size=25`)
     - `POST /api/v1/companies/{company_id}/drivers`
     - `PATCH /api/v1/companies/{company_id}/drivers/{driver_id}` (carries `version`)
     - `DELETE /api/v1/companies/{company_id}/drivers/{driver_id}` (accepts `?confirm=false|true`)
     - `POST /api/v1/companies/{company_id}/drivers/{driver_id}/restore`
   - Add `frontend/src/api/drivers.api.ts` (typed client and TanStack Query hooks; no refetch on focus, `tdrs/T001`).
6. UI:
   - Build `frontend/src/components/DriversTab.tsx` in the company's `Drivers` tab with the parts in `engineering/design-system/components.md` (`Table`, `Badge`, `Button`, `Input`, `Label`, `Switch`, `Dialog`, `ConfirmDialog`, `Dropdown menu`, `Skeleton`, `EmptyState`, `ConflictMessage`):
     - Columns: full name, phone exactly as saved (`+201001234567`, `P006` rule 6), status badge, and row actions (`Edit`, `Delete` or `Restore`) behind a "More" menu.
     - Search box (name or phone), a "Show archived" `Switch` (off by default), and an Add / Edit driver dialog with instant Zod feedback, the backend's phone message under the phone field, and `409 EDIT_CONFLICT` handled by reloading the driver.
     - A destructive confirmation naming the driver ("Delete driver Ahmed Samir?") before archiving; `409 ALREADY_EXISTS` shown under the phone field on add, edit and restore.
     - Empty state "No drivers yet. Add driver", skeleton rows while loading, full keyboard use, token-only styling (`npm run check:tokens`).

## Acceptance Criteria
- [x] Add a driver with `0100 123 4567`: it shows only in Company A, as `+201001234567`. Add one with `+966 50 123 4567`: it's saved with its own country code (`P006`). *(Backend/API half verified in `tests/test_drivers.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] A missing phone, an invalid phone, a one-letter name or a name over 60 characters won't save, with the reason under the field (`P006`). *(Backend/API half verified in `tests/test_drivers.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] The same phone twice among Company A's active drivers is refused (`409 ALREADY_EXISTS`); the same phone in Company B is accepted (`P006`). *(Verified on PostgreSQL `18.6` in `tests/test_drivers.py`.)*
- [x] Searching `100 123` or `Ahmed` finds the driver; the list is ordered by name A to Z (`P006`). *(Backend/API half verified in `tests/test_drivers.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Editing a driver saves it and logs the old and new values; a stale edit returns `409 EDIT_CONFLICT` (`P013`, `tdrs/T003`). *(Backend/API half verified in `tests/test_drivers.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Deleting a driver asks first, then archives it; "Show archived" shows it with Restore; Restore is refused if another active driver in Company A now has the phone (`P006`). *(Backend/API half verified in `tests/test_drivers.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] A driver archived over 90 days ago with no history is removed by `uv run python -m app.cli clean-up`, logging `driver.removed_for_good` (`P001`, `tdrs/T009`). *(Verified on PostgreSQL `18.6` in `tests/test_drivers.py`.)*
- [x] All backend checks (ruff, mypy, pytest on `maatora_test`) and frontend checks (tsc, eslint, prettier, vitest, `check:tokens`) pass. *(Backend gates pass: 69/69 pytest, ruff/mypy 0 errors; frontend gates pass on 2026-12-20: `npm ci`, `tsc`, `eslint`, `prettier`, `vitest` 62/62, `check:tokens`.)*

## Blockers
None.

## Open Questions
- 2026-12-13 · How is a driver's phone shown? (spaced `+20 100 123 4567` vs as stored `+201001234567`; Recommended: spaced) → As stored, `+201001234567` (lumidren). Added to `P006` rule 6.
- 2026-12-13 · Full name limits? (1–100 characters vs 2–60 characters; Recommended: 1–100) → 2–60 characters, any language (lumidren). Added to `P006` rule 6.
- 2026-12-13 · What does search match? (name or phone vs name only; Recommended: name or phone) → Name or phone (lumidren). Added to `P006` rule 7.
- 2026-12-13 · List order? (name A to Z vs newest first; Recommended: name A to Z) → Name A to Z (lumidren). Added to `P006` rule 7.
