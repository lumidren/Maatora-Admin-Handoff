# T005 — Live data transport

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend).

## Decision

- **Shipments list & 7-day activity (`P008`, `P010`):** On-demand HTTP `GET` triggered only on view open or clicking **Refresh** — zero background polling
- **Active (`In Progress`) shipment detail (`P008`, `P011`):** HTTP short-polling every **30 seconds** (`GET /api/v1/shipments/{id}/live`) while open; stops immediately on leave, `401`, or non-`In Progress` status
- **Response rules:** Backend computes `out_of_range` (against shipment temp limits, `P011`) and `is_offline` (via env `DEVICE_OFFLINE_MINUTES=4`, `P011`), and returns `200` with `device: null` / `reading: null` if no device or reading exists (`P008` rule 10)
- **Logging each opening (`P011`, `P013`):** the server decides when a new viewing starts, so leaving a flag out can't hide one. Each `/live` call updates one small `live_view_visits` row (admin, shipment, session `jti`, time of last call), pruned on sign-out and after 12 hours by the cleanup job. A call starts a new viewing — and writes one `live_data.opened` entry to the activity log (`tdrs/T009`) — when it carries `?opened=true` (the page sends it on its first call) **or** when that admin's last call for that shipment in that session was more than 90 seconds ago. The automatic 30-second calls inside one viewing write nothing.
- **Telemetry source:** Generated sample readings (location, temperature, device status, device warnings, timestamp — no door/stop counts, `P010`) in PostgreSQL `telemetry_readings`, linked to the same `devices` record as stock (`P009`) — no EMQX MQTT broker, WebSockets or SSE

## Why

- **Manual `GET` on lists/stats *(vs always-on polling)*:** Matches `P008` and `P010` exactly while avoiding unnecessary DB load.
- **30-second HTTP polling *(vs WebSockets / SSE)*:** At a 30-second cadence for internal admins, standard HTTP polling needs zero extra libraries, stateful connections or reconnect logic, and naturally runs JWT auth (`tdrs/T004`), out-of-range checks and opening logs on each call (`P011`).
- **Server-side viewing detection *(vs trusting `?opened=true` alone)*:** With the flag alone, a page that never sends it could read live data with no log entry, which breaks `P013`'s "log everything". The 90-second gap is three missed polls, so a viewing that is still open never counts twice, and one that was closed and opened again a few minutes later counts again.
- **PostgreSQL `telemetry_readings` *(vs live EMQX broker)*:** Standalone new system (`P001`) running locally without Docker (`tdrs/T008`); reading generated sample rows from PostgreSQL proves real-DB queries now and lets a future EMQX worker write to the same table without changing any API endpoint.

## Consequences

- **Frontend timer & auth sync:** lumidren's UI runs the 30-second timer only on `In Progress` shipment details and clears it on unmount, tab close, status change (`Completed`/`Cancelled`), or `401`; `/live` polls do **not** extend the 2-hour sliding JWT expiry (`tdrs/T004`).
- **Opening again within 90 seconds:** leaving a shipment and opening it again quickly still sends `?opened=true`, so it is logged as a new viewing. The 90-second rule is only the safety net for a page that doesn't send the flag.
- **`live_view_visits` is not the log:** it is a working table that is updated in place; the audit record is the `live_data.opened` entry in the activity log, which can't be changed (`tdrs/T009`).
- **No refetch on focus:** lists and 7-day stats are not refetched when the browser window regains focus or the network reconnects (`tdrs/T001`), so they change only on Refresh.
- **Backend guards:** `GET /api/v1/shipments/{id}/live` enforces `Sec-Fetch-Site: same-origin` (when present), non-navigate `Sec-Fetch-Mode`, and `X-Requested-With: fetch` on cookie-authenticated calls (`403 BAD_ORIGIN`, `tdrs/T004`), rejects non-`In Progress` shipments (`409 NOT_IN_PROGRESS`, `tdrs/T003`), resolves the device strictly through that shipment's truck's active installation (`P003` isolation; one device per truck, `P007` rule 4), and filters readings by `recorded_at >= installation.created_at` so prior-company telemetry can never leak if a device moves.
- **Offline timing:** a device turns Offline 4 minutes after its last reading, and the open page shows it at its next 30-second poll, so on screen it can take up to 4 minutes 30 seconds (`P011`).
- **Performance & demo:** Index `telemetry_readings` on `(device_id, recorded_at DESC)`, and include a telemetry generator script in `backend/seed/` (`tdrs/T008`) to insert newer readings live during demos.
