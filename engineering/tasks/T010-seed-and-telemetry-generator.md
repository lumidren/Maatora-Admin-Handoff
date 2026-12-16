# T010 · Demo seed script and sample telemetry generator

Status: Blocked
Depends on: tasks/T002, tasks/T003, tasks/T004, tasks/T005, tasks/T006, tasks/T007, tasks/T008, tasks/T009, tasks/T011, tasks/T012, tasks/T013
Specs: P001, P002, P003, P004, P005, P006, P007, P008, P009, P010, P011, P013, P014, tdrs/T002, tdrs/T004, tdrs/T005, tdrs/T008, tdrs/T009
Owner: Omar
Planned: 2026-12-12

## What
Build the idempotent local database seed script (`backend/seed/seed.py`) and the live demo sample telemetry generator (`backend/seed/telemetry_generator.py`) so any developer machine running PostgreSQL `18.6` can populate realistic multi-company cold-chain demo data (with initial admin credentials read strictly from `backend/.env`) and insert live sample `telemetry_readings` during Phase 2 demos without Docker or EMQX.

## Why
`P001` rule 4, `tdrs/T005`, and `tdrs/T008` specify a standalone local system using Omar's generated sample telemetry in PostgreSQL `telemetry_readings` and an idempotent `uv run python seed/seed.py` setup step. Having reproducible demo data covering every PRD scenario (Active/Inactive companies, Egyptian plates, multi-company driver, purchases with/without cost, installed/fault/archived devices, auto-subscriptions, Fault alerts, all 5 shipment statuses, 7-day Cairo-time telemetry, and live `In Progress` telemetry) makes local development, acceptance testing, and the Phase 2 demo video fast and reliable.

## How
1. Database:
   - Waits for the owner's database schema, which hasn't been handed over yet (`engineering/database.md`). When it arrives, run `/groom-task` on this task to write this step from his schema.
2. Repository:
   - Reuse existing repositories through Layer-3 Services (`backend/seed/` acts as a Layer-2 CLI entry point like `app/cli.py`, never bypassing constraints or hash-chain locking).
   - Ensure `live_repository.py` (from `tasks/T009`) exposes a clean batch/single insert helper for `telemetry_readings` called via `live_service.py`, and ensure `backend/pyproject.toml` installs `app` as an editable package (or `seed/` resolves `backend/` on `sys.path`) so running `uv run python seed/seed.py` from `backend/` never raises `ModuleNotFoundError`.
3. Validation schema:
   - Define a dedicated `SeedSettings` model (`ConfigDict(hide_input_in_errors=True)`, `SecretStr` for `SEED_ADMIN_PASSWORD`) inside `backend/seed/` (never making `SEED_ADMIN_*` required on `app/core/settings.py`, so FastAPI and pytest boot cleanly without seed vars) reading `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, `SEED_ADMIN_FULL_NAME` (plus optional second demo admin; documented in `backend/.env.example`, never hardcoded in the repo per `tdrs/T008`), validating seeded admin passwords through `tasks/T003`'s `P002` rule 11 validator (`>= 10` chars with letter + number), and **never** printing passwords or secrets to stdout/stderr or `activity_log`.
4. Service:
   - Build `backend/seed/seed.py` creating/fetching the initial seeded admin **first** and passing that actor `admin_id` into downstream Services (so `NOT NULL` columns like `stored_files.uploaded_by` and `shipments.cancelled_by` are populated accurately and `activity_log` records real admin attribution), checking natural unique keys for **every** entity so running `uv run python seed/seed.py` repeatedly creates zero duplicate rows, zero orphan PDFs in `UPLOAD_DIR`, and keeps a valid `activity_log` hash chain:
     - **Admins** (key: lowercase `email`): initial admin(s) from `backend/.env`.
     - **Companies & contracts** (keys: `companies.name`, `(company_id, contracts.number)`): at least 2 Active companies (each with a minimal valid `%PDF-1.4` signed contract PDF written to `UPLOAD_DIR` only when the contract does not yet exist, using fixed past dates so re-runs stay idempotent across calendar days) and 1 Inactive company (to demonstrate `P003`/`P008` Inactive rules), plus an optional `--extra-companies 26` flag for proving `P003` page-2 pagination.
     - **Fleet** (keys: normalised `trucks.plate`, `(company_id, drivers.phone)`): active trucks with valid normalised Egyptian Arabic plates (`P005`), an archived truck with shipment history (note: do **not** seed an unused >90-day archived truck that FastAPI's startup cleanup thread would immediately delete and break re-seed idempotency — 90-day purge is proven in `tasks/T002`/`tasks/T005` pytest fixtures), and drivers with E.164 phones including one person driving for two companies (`P006`).
     - **Stock, installations, subscriptions & alerts** (keys: purchase `(purchased_on, model, bought_by, received_by)` with fixed past dates, `devices.code`, `(device_id, truck_id, installed_on)`, `(installation_id, fault_on)`): hardware purchases (with and without optional EGP `total_cost`, one with a minimal valid `%PDF-1.4` receipt PDF created only when absent), devices in all 4 states (`in_stock`, `installed`, `fault`, `archived`), active and past `device_installations` (backdating `device_installations.created_at` on historical demo installations via the seed helper so 7-day historical telemetry aligns cleanly with both `T009`'s `recorded_at >= installation.created_at` guard and future `P010` 7-day stats), auto-created active/ended `subscriptions`, and `open` + `resolved` Fault `alerts` (`P007`, `P009`, `P014`).
     - **Shipments** (key: `shipments.code`): representative shipments across all 5 statuses — `draft` (including one with no company, `P008` rule 2), `planned`, `in_progress` (at least one with an installed device such as `S-101` and one with a truck having no device to demonstrate `"No device installed"` per `P008` rule 10), `completed`, and `cancelled` (with cancel reason). For historical `Completed` / multi-day `In Progress` demo shipments spanning the last 7 Cairo calendar days (`P010`), pass explicit demo timestamps via a dedicated seed helper rather than relying on wall-clock `now()`.
     - **Sample telemetry** (idempotent by construction): insert 7 days of historical Cairo-time `telemetry_readings` using **deterministic Cairo wall-clock timestamps** per day (e.g., fixed `09:00:00` and `14:00:00` `'Africa/Cairo'` per date, keyed on `(device_id, recorded_at)` so re-runs never duplicate rows; covering both in-range readings and out-of-range spikes during `In Progress` shipment windows for `P010` 7-day stats); for fresh live readings on active `In Progress` shipments (`P011`), first check `EXISTS (SELECT 1 FROM telemetry_readings WHERE device_id = :id AND recorded_at >= :installation_created_at)` and insert one fresh reading **only** when none exists yet so running `seed.py` a second time 2 seconds later inserts zero duplicate rows.
5. Action / controller:
   - Wire `backend/seed/seed.py` runnable from `backend/` via `uv run python seed/seed.py` (`tdrs/T008`).
   - Build `backend/seed/telemetry_generator.py` runnable from `backend/` via `uv run python seed/telemetry_generator.py` with explicit CLI flags:
     - `--once` (insert one realistic reading per active `In Progress` shipment's installed device and exit `0`)
     - `--interval <seconds>` (default `30`; loops cleanly until `SIGINT`/`SIGTERM`)
     - `--shipment <code>` (target one active shipment, e.g. `S-101`; exits non-zero with a clear message if the shipment does not exist, is not `in_progress`, or has no installed device)
     - `--temp <float>` (override generated temperature, e.g. `9.0` to prove out-of-range highlighting in `P011` AC #3)
     - `--warning "<text>"` (attach a sample device warning note, distinct from `P014` Fault alerts)
   - Stopping the generator lets demos prove the 4-minute `Offline` warning (`P011` AC #4) directly on the real database.
   - Add pytest tests against `maatora_test` (with `tmp_path` `UPLOAD_DIR`) executing the exact CLI commands (`uv run python seed/seed.py` twice via subprocess, proving zero duplicate rows — including `telemetry_readings` — and zero duplicate PDFs; `uv run python -m app.cli check-log-chain` exiting `0`; `uv run python seed/telemetry_generator.py --once --shipment S-101 --temp 9.0` triggering `out_of_range: true` on `GET /api/v1/shipments/{id}/live`, and exiting non-zero on an invalid/non-`in_progress` shipment).
6. UI:
   - `N/A — backend seed and demo telemetry CLI tooling (tdrs/T005, tdrs/T008); seeded records and generated readings are displayed directly by the UI pages built in tasks/T004–T009 and lumidren's P006/P008/P010 tasks.`

## Acceptance Criteria
- [ ] Running `uv run python seed/seed.py` from `backend/` against a freshly migrated PostgreSQL `18.6` database succeeds without `ModuleNotFoundError` and populates admins (from `backend/.env`), companies + valid `%PDF-` contract PDFs, trucks, drivers, purchases + valid `%PDF-` receipt PDF, devices in all 4 states, installations + auto-subscriptions + Fault alerts, shipments in all 5 statuses, and 7-day + current `telemetry_readings` (`tdrs/T008`).
- [ ] Running `uv run python seed/seed.py` a second time exits `0` with zero duplicate records (including `telemetry_readings`) and zero duplicate files in `UPLOAD_DIR`, and `uv run python -m app.cli check-log-chain` exits `0` (`tdrs/T008`, `tdrs/T009`).
- [ ] No admin passwords or secrets are hardcoded anywhere in `backend/seed/` or printed to stdout/stderr/tracebacks (verified with weak-password validation error test), and FastAPI/pytest still boot cleanly when `SEED_ADMIN_*` env vars are unset (`tdrs/T004`, `tdrs/T008`).
- [ ] Running `uv run python seed/telemetry_generator.py --once --shipment S-101 --temp 9.0` inserts a real `telemetry_readings` row for `S-101`'s installed device that shows up highlighted as `out_of_range` on `GET /api/v1/shipments/{id}/live` and in `LiveReadingPanel` within 30 seconds; passing an unknown or non-`In Progress` shipment exits non-zero (`P011` AC #2 & AC #3, `tdrs/T005`).
- [ ] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app seed`, and `uv run pytest` (on `maatora_test`) all exit `0`.

## Blockers
- The owner's database schema hasn't been handed over yet (`engineering/database.md`); this task's Database step is written from it once it arrives.

## Open Questions
- 2026-12-12 · Dependency on lumidren's not-yet-numbered Drivers (`P006`) and Shipments (`P008`) tasks? (Mark `Status: Blocked` with explicit Blocker until lumidren plans `P006`/`P008`, then link exact task IDs via `/groom-task` vs keep `To Do`; Recommended: `Blocked` per `plan-task` Step 9) → Marked `Blocked` (`Owner: Omar`) with explicit Blocker; link exact `P006`/`P008` task IDs via `/groom-task T010` once planned.
- 2026-12-13 · Database step removed until the owner hands over his database schema (lumidren). Re-plan it with `/groom-task` when the schema arrives.
