# T009 · Live data tracking for In Progress shipments

Status: Blocked
Depends on: tasks/T002, tasks/T003, tasks/T004, tasks/T005, tasks/T006, tasks/T007, tasks/T011, tasks/T012, tasks/T013
Specs: P001, P003, P007, P008, P011, P012, P013, P014, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T004, tdrs/T005, tdrs/T006, tdrs/T007, tdrs/T008, tdrs/T009
Owner: Omar
Planned: 2026-12-12

## What
Build live data tracking for open **In Progress** shipments: PostgreSQL `telemetry_readings` and `live_view_visits` tables, `GET /api/v1/shipments/{id}/live` computing `out_of_range` temperature warnings and `is_offline` (4-minute threshold) from the truck's active installed device, server-side viewing detection (`?opened=true` or >90-second gap) writing `live_data.opened` to `activity_log` while ignoring automatic 30-second polls (and never extending sliding JWT expiry on polls), and the `LiveReadingPanel` UI polling every 30 seconds inside an open `In Progress` shipment.

## Why
`P011` and `tdrs/T005` require two strictly separated data-loading modes: manual Refresh only on shipment lists and 7-day stats, and automatic 30-second HTTP short-polling inside an open `In Progress` shipment with tamper-proof server-side audit logging of every viewing opening (`P011` rule 6, `P013`). Creating `telemetry_readings` here also unlocks `tasks/T010` (demo seed + live telemetry generator) and lumidren's 7-day stats task (`P010`).

## How
1. Database:
   - Waits for the owner's database schema, which hasn't been handed over yet (`engineering/database.md`). When it arrives, run `/groom-task` on this task to write this step from his schema.
2. Repository:
   - Add SQLAlchemy models in `backend/app/models/live.py` (`TelemetryReading`, `LiveViewVisit`).
   - Add `backend/app/repositories/live_repository.py`:
     - `get_latest_reading_for_device(device_id, since: datetime)` using the `(device_id, recorded_at DESC)` index (`WHERE device_id = :device_id AND recorded_at >= :since ORDER BY recorded_at DESC LIMIT 1`) so readings recorded while a device belonged to a previous company can **never** leak after the device moves (`P001` rule 6, `P003` rule 9).
     - `insert_telemetry_reading(...)` (reused by tests and `tasks/T010` seed/telemetry generator).
     - `record_visit_and_get_previous(admin_id, shipment_id, session_jti, called_at)`: runs `INSERT INTO live_view_visits (admin_id, shipment_id, session_jti, last_called_at) VALUES (:admin_id, :shipment_id, :session_jti, :called_at) ON CONFLICT (admin_id, shipment_id, session_jti) DO NOTHING RETURNING 1`. If `1` row is returned, this is the first call for this `(admin, shipment, session)` — return `None` directly; if `0` rows are returned, run `SELECT last_called_at FROM live_view_visits WHERE ... FOR UPDATE`, capture `prev_last_called_at`, update `last_called_at = called_at`, and return `prev_last_called_at` so both first-call safety-net logging and concurrency locking work without races (`tdrs/T005`).
     - `delete_visits_for_session(admin_id, session_jti)` (using the PK prefix `admin_id`, wired into `auth_service.logout` in `tasks/T003`) and `prune_stale_visits()` (`DELETE FROM live_view_visits WHERE last_called_at < now() - interval '12 hours'`, registered into `cleanup_service.py` in `tasks/T002`) so `live_view_visits` never grows unbounded.
   - Calls `session.flush()` inside `try/except IntegrityError` only; never `commit()`.
3. Validation schema:
   - Add `backend/app/schemas/live_schemas.py` (`extra="forbid"`):
     - `LiveDeviceSummary` (`id`, `code`, `serial_number`, `model`).
     - `TelemetryReadingCreate` & `LiveTelemetryPayload` (`recorded_at: AwareDatetime`, `latitude: Decimal`, `longitude: Decimal`, `temperature_c: Decimal`, `device_status: str` `max_length=64`, `warning_note: str | None` `max_length=500` — enforced identically on insert in `T009`/`T010` so response serialization can never fail).
     - `LiveReadingResponse` (`shipment_id`, `shipment_code`, `temp_min_c`, `temp_max_c`, `device: LiveDeviceSummary | None`, `reading: LiveTelemetryPayload | None`, `out_of_range: bool`, `is_offline: bool`, `warnings: list[str]`, `checked_at: AwareDatetime`).
4. Service:
   - Add `backend/app/services/live_service.py`:
     - `get_shipment_live_data(shipment_id, admin, session_jti, opened: bool)`:
       - Loads shipment via shipment repository (`404 NOT_FOUND` if missing).
       - Enforces `shipment.status == 'in_progress'`; otherwise raises `409 NOT_IN_PROGRESS` (`tdrs/T003`, `tdrs/T005`).
       - **First (before branching on `device is None`),** updates `live_view_visits` via `record_visit_and_get_previous(...)`; writes one `live_data.opened` entry to `activity_log` (`admin_id = admin.id`, `record_type = 'shipment'`, `record_id = str(shipment.id)`, `company_id = shipment.company_id`, `details = {'shipment_code': shipment.code, 'trigger': 'explicit' if opened else 'gap_safety_net'}`) inside the same transaction **only** when `opened is True` OR `prev_last_called_at is None` OR `(now - prev_last_called_at) > timedelta(seconds=90)`. Automatic 30-second calls inside one viewing write zero `activity_log` rows (`P011` rule 6, `tdrs/T005`, `tdrs/T009`).
       - Resolves the installed device strictly through `shipment.truck_id` → active `device_installations` (`removed_on IS NULL`, enforcing `P003` isolation and `P007` one device per truck).
       - If no device is installed, commits the `live_view_visits` / `activity_log` transaction and returns `device=None`, `reading=None`, `out_of_range=False`, `is_offline=False`, `warnings=[]` (`200 OK`, `P008` rule 10, `tdrs/T005`).
       - If a device is installed, fetches latest `telemetry_readings` row with `recorded_at >= installation.created_at` (blocking cross-company telemetry leakage if the device moved between companies); computes `out_of_range` (`reading is not None and (reading.temperature_c < shipment.temp_min_c or reading.temperature_c > shipment.temp_max_c)`) and `is_offline` (`reading is None or (now - reading.recorded_at) >= timedelta(minutes=settings.DEVICE_OFFLINE_MINUTES)` where `DEVICE_OFFLINE_MINUTES=4`, `P011` rule 5); builds `warnings` list from out-of-range temperature, Offline status, and `reading.warning_note` — never writing to the `alerts` table (`P011` rule 2, `P014` rule 3).
5. Action / controller:
   - Add `backend/app/actions/live_actions.py`:
     - `GET /api/v1/shipments/{shipment_id}/live` (`?opened=false|true`, default `false`).
     - **Critical session & CSRF rules (`tdrs/T004`, `tdrs/T005`):** use a dedicated FastAPI dependency `require_admin_live(opened: bool = False, ...)` that:
       1. Blocks cross-site and cross-port `localhost` state-changing `GET` CSRF: if `Sec-Fetch-Site` is present it **must** equal `"same-origin"` and `Sec-Fetch-Mode` must not be `"navigate"`; when **this request** authenticates via cookie (rather than an `Authorization: Bearer` header under `ALLOW_BEARER_AUTH=true` — never disabling the cookie check globally when `ALLOW_BEARER_AUTH=true`), requires a custom fetch header `X-Requested-With: fetch` — returning `403 BAD_ORIGIN` on violation (preventing forged `live_data.opened` entries and silent sliding-session keepalives).
       2. Calls `verify_session(..., refresh_sliding=opened)` so automatic 30-second polls (`opened=false` / omitted) **never** refresh the 2-hour sliding JWT cookie expiry, while explicit openings (`opened=true`) refresh normally; always sends `Cache-Control: no-store`.
   - Add `frontend/src/api/live.api.ts`:
     - TanStack Query hook enabled only while `shipment.status === 'in_progress'`, forwarding TanStack Query's `AbortSignal` (`queryFn: ({ signal }) => ...`) into `fetch(..., { signal })` so in-flight polls abort immediately on unmount/route leave, sending `X-Requested-With: fetch` on every call, tracking the initial `?opened=true` flag keyed by `shipmentId` (StrictMode-safe and resetting cleanly when switching shipments on a mounted view) and omitting it (`opened=false`) on subsequent polls; sets `retry: false` on `4xx` errors and `refetchInterval: (query) => (query.state.error ? false : 30_000)` so polling stops immediately without retry loops on unmount, status change (`Completed`/`Cancelled`), `409 NOT_IN_PROGRESS`, or `401` (`tdrs/T005`).
6. UI:
   - Build `frontend/src/components/LiveReadingPanel.tsx` (using `Card`, `Badge`, `Skeleton` from `engineering/design-system/components.md:36`) and mount it inside the open `In Progress` shipment detail view (built by lumidren's `P008` task):
     - Renders fixed-layout fields (`tabular-nums`, zero layout jump on 30-second refresh): `"No device installed"` cleanly when `device === null` (`P008` rule 10); `"Offline"` `warning` badge + `"No readings received yet"` when `device !== null && reading === null`; otherwise latitude & longitude coordinates (no map in this release, `P011` rule 7), temperature formatted as `"5.5 °C"` with status `Badge` (`success` in range, `destructive` out of range, `warning` offline — displaying **both** `Offline` and `Out of range` badges when both hold simultaneously), device status, reading timestamp (`"10 Dec 2026, 14:05"` in 24-hour Cairo time, always shown next to the reading so staleness is visible), and any `Warnings` (never labeled "Alerts", `P011` rule 2 & `P014` rule 3), plus a standard error state with a **Retry** button (`usage.md:35`).
     - Confirm shipment list views keep manual `RefreshButton` only (`refetchOnWindowFocus: false`, `refetchOnReconnect: false`, zero polling).
     - Token-only styling (`npm run check:tokens`), keyboard-accessible, `1024 px` / `200%` zoom compliant (`P012`).

## Acceptance Criteria
- [ ] Calling `GET /api/v1/shipments/{id}/live` on a `Draft`, `Planned`, `Completed`, or `Cancelled` shipment returns `409 NOT_IN_PROGRESS`; an `In Progress` shipment whose truck has no installed device returns `200` with `device: null` / `reading: null`, still records `live_view_visits` / `live_data.opened`, and renders `"No device installed"` (`P008` rule 10, `P011` rule 3 & 6, `tdrs/T005`).
- [ ] Calling `GET /api/v1/shipments/{id}/live` via a cookie-authenticated cross-site/same-site request (`Sec-Fetch-Site: cross-site` or `same-site`, `Sec-Fetch-Mode: navigate`, or missing `X-Requested-With: fetch`) returns `403 BAD_ORIGIN` and writes nothing to `live_view_visits` or `activity_log`; `maatora_app` cannot `UPDATE` or `DELETE` `telemetry_readings`.
- [ ] When a device moves from Company A to Company B (tested with Company A's reading committed in a separate transaction before Company B's installation so timestamps differ), Company B's `In Progress` shipment never shows Company A's older `telemetry_readings` (returns `reading: null` and `is_offline: true` until a post-install reading arrives) (`P001` rule 6, `P003` rule 9).
- [ ] With an `In Progress` shipment (`S-101`) open, inserting a new `5.5 °C` reading into `telemetry_readings` appears in `LiveReadingPanel` within 30 seconds without clicking anything; shipment lists do **not** update until **Refresh** is clicked, even after switching windows (`P011` AC #1 & AC #2).
- [ ] A reading of `9 °C` on a shipment with limits `2` to `8 °C` sets `out_of_range: true`, highlights the temperature in `LiveReadingPanel`, and adds **nothing** to the company's `Alerts` tab (`P011` AC #3, `P014` AC #4).
- [ ] When readings stop, `is_offline` flips to `true` at `4` minutes (`DEVICE_OFFLINE_MINUTES=4`), showing the `Offline` warning badge and last reading timestamp on the next 30-second refresh (`P011` AC #4).
- [ ] Opening `S-101`'s live data logs one `live_data.opened` entry in `activity_log`; subsequent 30-second polls within 90 seconds write zero log entries and do **not** send a refreshed sliding session cookie (`Set-Cookie`); a raw **first** call without `?opened=true` AND a raw poll after a >90-second gap both log `live_data.opened`; logging out deletes that session's `live_view_visits` rows (`P011` rule 6, `P013` AC #1, `tdrs/T004`, `tdrs/T005`).
- [ ] Leaving the shipment detail page or transitioning the shipment out of `In Progress` aborts in-flight requests and stops the 30-second polling timer immediately with zero retry spam (`tdrs/T005`).
- [ ] All backend (`ruff`, `mypy`, `pytest` on `maatora_test`) and frontend (`tsc`, `eslint`, `prettier`, `vitest`, `check:tokens`) gates pass.

## Blockers
- The owner's database schema hasn't been handed over yet (`engineering/database.md`); this task's Database step is written from it once it arrives.

## Open Questions
- 2026-12-12 · Dependency on lumidren's not-yet-numbered Drivers (`P006`) and Shipments (`P008`) tasks? (Mark `Status: Blocked` with explicit Blocker until lumidren plans `P006`/`P008`, then link exact task IDs via `/groom-task` vs keep `To Do`; Recommended: `Blocked` per `plan-task` Step 9) → Marked `Blocked` (`Owner: Omar`) with explicit Blocker; link exact `P006`/`P008` task IDs via `/groom-task T009` once planned.
- 2026-12-13 · Database step removed until the owner hands over his database schema (lumidren). Re-plan it with `/groom-task` when the schema arrives.
