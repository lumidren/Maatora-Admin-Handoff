# T005 · Company trucks: add, edit, archive, and restore

Status: Done
Depends on: tasks/T002, tasks/T003, tasks/T004
Specs: P001, P003, P005, P012, P013, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T004, tdrs/T006, tdrs/T007, tdrs/T008, tdrs/T009
Owner: lumidren
Planned: 2026-12-12
Groomed: 2026-12-19

## What
Build full per-company truck management inside each company's `Trucks` tab: add, edit (with optimistic `version` locking), soft-delete (archive with confirmation dialog), "Show archived" filter, and restore — enforcing Egyptian license plate normalisation and cross-company uniqueness among active trucks, Arabic plate rendering inside the English layout, strict company isolation, activity logging, and registration into the 90-day cleanup job.

## Why
Trucks are the core fleet asset inside every company tab (`P005`) and a direct prerequisite for installing monitoring devices (`P007`) and assigning shipments (`P008`). Building trucks as its own single-problem task (separate from Drivers and Devices per `/plan-task` Rule 5) keeps scope under one day and locks down the composite `(company_id, id)` unique key and Egyptian plate normalisation rules before dependent features build on them.

## How
1. Database:
   - Add an Alembic migration creating `trucks` exactly as specified in `engineering/database.md`:
     - `id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY`
     - `company_id bigint NOT NULL REFERENCES companies(id) ON DELETE RESTRICT`
     - `plate text NOT NULL` (stored normalised)
     - `model text NULL CHECK (char_length(model) BETWEEN 1 AND 100)` (`P005` rule 9)
     - `note text NULL CHECK (char_length(note) <= 500)` (`P005` rule 9)
     - `archived_at timestamptz NULL`, `archived_by bigint NULL REFERENCES admin_users(id) ON DELETE RESTRICT`
     - `version integer NOT NULL DEFAULT 1 CHECK (version >= 1)`
     - `created_at timestamptz NOT NULL DEFAULT now()`, `updated_at timestamptz NOT NULL DEFAULT now()`
   - Add `CONSTRAINT trucks_plate_normalised CHECK (plate ~ '^[ء-ي]{1,3}[0-9]{1,4}$' AND plate !~ '[آأإةي]')`, `CONSTRAINT trucks_archived_pair CHECK ((archived_at IS NULL) = (archived_by IS NULL))`, `CONSTRAINT trucks_company_id_id_key UNIQUE (company_id, id)` (for composite FKs in `device_installations` and `shipments`), partial unique index `trucks_plate_active_key ON trucks (plate) WHERE archived_at IS NULL` (`P005`, `tdrs/T002`), index `trucks_company_idx ON trucks (company_id, archived_at)`, and run `GRANT SELECT, INSERT, UPDATE, DELETE ON trucks TO maatora_app;` (`DELETE` is required for the 90-day cleanup lifespan thread running under `maatora_app`, `tdrs/T008`, `tdrs/T009`).
2. Repository:
   - Add `backend/app/models/truck.py`.
   - Add `backend/app/repositories/truck_repository.py`:
     - List trucks scoped strictly to `company_id` (hiding `archived_at IS NOT NULL` unless `show_archived=true`, deterministic `ORDER BY plate ASC, id ASC`, paginated `{items, total, page, page_size}`). When `?search=` is provided (`max_length=100`, every pattern built with `escape_ilike()` and `ESCAPE '\\'` from `tasks/T001`), apply the non-throwing `normalize_plate()` helper to the query when matching `trucks.plate`, never the rejecting plate validator, because admins search partial plates such as `"ط ٣"` or models such as `"Volvo"` (so searching `"ط ٣٤٥"` matches stored `"ط345"`) while matching raw text against `model` and `note`.
     - Get by `(company_id, truck_id)`; create; update with `version` check (incrementing `version` and explicitly setting `updated_at = now()`); archive (`archived_at = now()`, `archived_by`, `updated_at = now()`, `version + 1`); restore (clearing `archived_at`/`archived_by`, `updated_at = now()`, `version + 1`), so an edit made from a stale screen gets `409 EDIT_CONFLICT`. Catch `UniqueViolation` on `trucks_plate_active_key` across **create, update, and restore** and translate to domain `ALREADY_EXISTS`. Calls `session.flush()` inside `try/except IntegrityError` only.
   - Update `company_repository.py` list counts so the Companies directory now shows each company's real active truck count (`P003` rule 2).
   - Register the 90-day unused-truck purge query in `cleanup_repository.py` (`archived_at < now() - interval '90 days'`, ready to add `NOT EXISTS` guards for shipments and installations when those tables are created in later tasks).
3. Validation schema:
   - Add shared Egyptian plate normaliser & validator in `backend/app/schemas/plate.py` and `frontend/src/schemas/plate.ts` (`tdrs/T007`): expose `normalize_plate()` (never throws, used by search) separately from the validator (rejects bad plates, used on save); strip all Unicode whitespace (`\s+`), convert Arabic-Indic digits `٠`–`٩` to Western `0`–`9`, unify Arabic letter variants (`أ`/`إ`/`آ` → `ا`, `ي` → `ى`, `ة` → `ه`), and match with `re.fullmatch` (anchored, so no extra characters before or after) an **explicit Arabic-letter allowlist** (`[ابتثجحخدذرزسشصضطظعغفقكلمنهوى]{1,3}[0-9]{1,4}` — never a broad `[\u0600-\u06FF]` range that wrongly matches tashkeel, tatweel, or punctuation; `P005` rule 1). *(Note: `tdrs/T007` saves normalised `ط345` with Western digits so the unique index holds; `P012` AC #5 renders plates inside `<bdi dir="rtl" lang="ar">` preserving Arabic letter-digit order.)*
   - Add `backend/app/schemas/truck_schemas.py` (`TruckCreate`, `TruckUpdate` requiring `version`, optional `model` 1–100 and `note` 0–500 per `P005` rule 9, `TruckResponse` with `id`, `company_id`, `plate`, `model`, `note`, `archived_at`, `version`) and `frontend/src/schemas/truck.schema.ts` (Zod `4.6.7`).
   - Add one shared valid/invalid plate test fixture JSON file run by both pytest and Vitest so backend and frontend plate rules never drift (`tdrs/T007`).
4. Service:
   - Add `backend/app/services/truck_service.py`:
     - Enforce company exists (`404 NOT_FOUND`) and never allow changing a truck's `company_id` (`P005` rule 2).
     - `create_truck`, `update_truck` (checks `version` → `409 EDIT_CONFLICT`; a `PATCH` on an archived truck is `409 INVALID_TRANSITION`), `archive_truck` (rejects already-archived truck cleanly with `409 INVALID_TRANSITION`; includes clean service guard hooks for `409 DEVICE_INSTALLED` and `409 CONFIRM_REQUIRED` / `?confirm=true` that later Devices and Shipments tasks wire to their repositories), and `restore_truck` (rejects already-active truck with `409 INVALID_TRANSITION`; returns `409 ALREADY_EXISTS` if another active truck now holds the normalised plate).
     - Write `truck.created`, `truck.updated` (with `{field: {old, new}}` diffs excluding unchanged fields), `truck.archived`, and `truck.restored` to `activity_log` in the same transaction (`P013`, `tdrs/T009`), always passing `company_id` explicitly to `activity_service.record_activity`; the clean-up's `truck.removed_for_good` takes its `company_id` from `DELETE ... RETURNING`.
5. Action / controller:
   - Add `backend/app/actions/truck_actions.py` (all routes protected by `require_admin`, which sets `Cache-Control: no-store` and refreshes the sliding cookie per `tdrs/T004`):
     - `GET /api/v1/companies/{company_id}/trucks` (`?search=`, `?show_archived=false`, `?page=1&page_size=25`)
     - `POST /api/v1/companies/{company_id}/trucks`
     - `PATCH /api/v1/companies/{company_id}/trucks/{truck_id}` (carries `version`)
     - `DELETE /api/v1/companies/{company_id}/trucks/{truck_id}` (accepts `?confirm=false|true`)
     - `POST /api/v1/companies/{company_id}/trucks/{truck_id}/restore`
   - Add `frontend/src/api/trucks.api.ts`.
6. UI:
   - Build `frontend/src/components/TrucksTab.tsx` inside `CompanyDetailPage`'s `Trucks` tab using shadcn/ui parts from `engineering/design-system/components.md` (`Table`, `Badge`, `Button`, `Input`, `Dialog`, `AlertDialog`, `Dropdown menu`, `Skeleton`, `ConflictMessage`) once lumidren pins `shadcn init` helpers in `tdrs/T006`:
     - Render every plate inside `<bdi dir="rtl" lang="ar">` in **tables, dialogs, and error/confirmation messages** (`P005` rule 8, `P012`, `tdrs/T006` with system Arabic font fallback for plates only), plus model, note, status badge, and row actions (`Edit`, `Delete` / `Restore`) inside a `Dropdown menu` ("More", `components.md:21`).
     - Search box (matches normalised plates, model, and note), `"Show archived"` toggle (off by default, `P005` rule 5 — *note for lumidren: add `Switch` to `engineering/design-system/components.md` per `usage.md` rule 7, or use a documented toggle control*), and Add / Edit truck dialog with instant Zod plate feedback and `409 EDIT_CONFLICT` reload handling.
     - Destructive `AlertDialog` naming the plate inside `<bdi dir="rtl" lang="ar">` (`"Delete truck …?"`, `engineering/design-system/usage.md` rule 4) for archiving, and inline `ConflictMessage` under the plate field (`components.md:41`) for `409 ALREADY_EXISTS` duplicate-plate errors on add/edit/restore.
     - Empty state `"No trucks yet. Add truck"`, skeleton loading rows, keyboard accessibility, and token-only styling (`npm run check:tokens`).

## Acceptance Criteria
- [x] Adding a truck with a valid Egyptian plate (e.g. `ط ٣٤٥` or `ط345`) saves and shows only inside Company A (never Company B), with the plate rendered in proper Arabic order inside `<bdi dir="rtl" lang="ar">` in tables, dialogs, and messages, and searching `"ط ٣٤٥"` finds it (`P005`, `P012`, `tdrs/T006`). *(Backend/API half verified in `tests/test_trucks.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] A missing or invalid plate (including diacritics/punctuation) is refused; adding, editing, or restoring a plate already used by another active truck (in any company), even with different spaces, Arabic-Indic vs Western digits, or letter variants (`أ` vs `ا`), is refused with `409 ALREADY_EXISTS` (`P005`, `tdrs/T007`). *(Backend/API half verified in `tests/test_trucks.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Editing a truck updates it and logs old/new field values (excluding unchanged fields) to `activity_log`; submitting a stale `version` returns `409 EDIT_CONFLICT` (`P013`, `tdrs/T003`). *(Backend/API half verified in `tests/test_trucks.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] Deleting a truck prompts confirmation, archives it (hiding it from the default list), and enabling "Show archived" displays it with a working Restore action (`P005`). *(Backend/API half verified in `tests/test_trucks.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] If an archived truck's plate is given to a new active truck, Restore is refused with `409 ALREADY_EXISTS` and a clear inline message (`P005` rule 7). *(Backend/API half verified in `tests/test_trucks.py`; UI half verified by hand in the browser against the real API and database on 2026-12-20.)*
- [x] A truck archived > 90 days ago with no history is removed for good by `uv run python -m app.cli clean-up` and writes a `truck.removed_for_good` entry to `activity_log` (`P001`, `tdrs/T009`). *(Verified in `tests/test_trucks.py::test_truck_90_day_cleanup_cli_removes_old_archived_and_preserves_chain` on PostgreSQL `18.6`.)*
- [x] Shared plate fixtures pass in both pytest and Vitest, and all backend (`ruff`, `mypy`, `pytest` on `maatora_test`) and frontend (`tsc`, `eslint`, `prettier`, `vitest`, `check:tokens`) gates pass. *(Shared fixture `shared/fixtures/plates.json` passes pytest and all backend gates pass: 63/63 pytest, ruff/mypy 0 errors; frontend gates pass on 2026-12-20: `npm ci`, `tsc`, `eslint`, `prettier`, `vitest` 62/62, `check:tokens`.)*

## Blockers
None.

## Open Questions
- 2026-12-12 · Scope of `tasks/T005`? (Trucks only per Rule 5 one-problem-per-task vs bundling Trucks + Drivers + Devices; Recommended: Trucks only) → Trucks only (`Owner: lumidren`); Drivers and Devices will be planned as separate follow-up tasks.
