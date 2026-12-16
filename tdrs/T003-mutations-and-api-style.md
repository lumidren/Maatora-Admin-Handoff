# T003 — Mutations and API style

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend). 

## Decision

- **API style & scoping:** Versioned REST JSON API under `/api/v1/` (`FastAPI 0.168.0`), with company-isolated sub-routes (`/api/v1/companies/{company_id}/trucks`, `/drivers`, `/devices`, `/shipments`, `/contracts`, `/subscriptions`, `/activity`, `/alerts`) per `P003`, `P004` and `P014`
- **Top-level routes:** `/api/v1/companies`, `/api/v1/shipments` (the main list, including Drafts without a company, `P008`), `/api/v1/devices` (Device stock, `P009`), `/api/v1/purchases` (Purchase history and receipts, `P009`), `/api/v1/activity-log` (the Activity log page, read-only, filtered by `?admin_id=`, `?action=`, `?company_id=`, `?from=` and `?to=`, `P013`, `tdrs/T009`) and `/api/v1/auth/*` (`tdrs/T004`). `/subscriptions` is read-only until payments are decided (`P004`). Alerts are acknowledged with `POST /api/v1/alerts/{id}/acknowledge` (`P014`). Companies have no `DELETE`; they are made Inactive with `PATCH` (`P003`).
- **Lists & queries:** Standard paginated shape `{ "items", "total", "page", "page_size" }` using `?search=`, `?status=`, `?show_archived=false`, `?page=1&page_size=25` (`P003`, `P008`, `P009`); `page_size` is capped at `100`
- **Mutations & transitions:** Standard verbs (`GET`, `POST`, `PATCH`, soft-delete `DELETE` supporting `?confirm=true` after a `409` warning per `P008`) plus explicit commands (`POST /api/v1/shipments/{id}/transition`, `/devices/{id}/install`, `/remove`, `/mark-fault`, `/mark-repaired`, `.../{id}/restore`)
- **Taking a device out of service is two different calls:** **Report fault** (called **Delete device** before, `P007`) in a company's Devices tab calls `POST /api/v1/devices/{id}/mark-fault`, which ends the installation and moves the device to Fault (`P007`, `P009`); it never archives. `DELETE /api/v1/devices/{id}` is used only from Device stock and archives a device that is not installed (`409` if it is).
- **Edit conflicts:** every `PATCH` body carries the record's `version` (`tdrs/T002`). If the record has been saved by someone else since it was loaded, the API returns `409 EDIT_CONFLICT` and saves nothing; the UI says the record was changed by someone else and offers to reload it.
- **File uploads/downloads:** `multipart/form-data` (`python-multipart 0.0.34`) for PDFs up to 10 MB (`P004`, `P009`), stored under UUID filenames in local `UPLOAD_DIR` with PostgreSQL metadata and streamed via authenticated `GET` endpoints
- **Error format:** Uniform JSON envelope `{ "error": { "code", "message", "details" } }` (`401` auth, `403` bad origin, `404` missing, `405` method not allowed, `409` conflict/confirmation needed, `413` PDF > 10 MB, `422` validation, `500` unexpected server error)
- **Error codes:** `error.code` is always one of a fixed list, shown in `/openapi.json`: `UNAUTHENTICATED`, `SESSION_EXPIRED` (`401`); `BAD_ORIGIN` (`403`, `tdrs/T004`); `NOT_FOUND` (`404`); `METHOD_NOT_ALLOWED` (`405`); `CONFIRM_REQUIRED`, `ALREADY_EXISTS`, `ALREADY_BOOKED`, `INVALID_TRANSITION`, `NOT_IN_PROGRESS` (`tdrs/T005`), `DEVICE_INSTALLED`, `EDIT_CONFLICT` (`409`); `FILE_TOO_LARGE` (`413`); `VALIDATION_FAILED`, `NOT_A_PDF` (`422`); `INTERNAL_ERROR` (`500`). A new code is added here before it is used.

## Why

- **REST JSON `/api/v1/` *(vs GraphQL / Server Actions)*:** Zero extra client/server query tooling, works with any frontend lumidren picks (`tdrs/T001`), and produces live `/openapi.json` docs automatically.
- **Company-scoped routes + standard list envelope:** Enforces `P003` company isolation in the URL contract itself and gives lumidren one reusable table/filter/pagination contract across Companies, Shipments and Device stock.
- **Explicit commands & soft-delete `DELETE` *(vs generic `PATCH` / hard delete)*:** Blocks illegal state jumps (`P008`, `P009`), preserves history (`P001`), and handles `P008`'s truck-on-active-shipment confirmation cleanly via structured `409` → `?confirm=true`.
- **Local `UPLOAD_DIR` + authenticated `GET` *(vs DB `BYTEA` or S3/MinIO)*:** Keeps 10 MB PDFs out of DB bloat and needs zero cloud or Docker setup for local demo (`P001`, `tdrs/T008`).
- **Uniform error envelope and fixed codes:** Lets the UI render field, size (`413`) and conflict (`409`) errors through one shared handler, and pick its message from the code instead of parsing text.
- **`version` on every edit *(vs last save wins)*:** Two admins can open the same truck or company; without it, the second save would silently undo the first.

## Consequences

- **Atomicity & file safety:** Every mutation commits inside one PostgreSQL transaction and returns the saved resource; if a DB transaction rolls back after writing a PDF, the orphaned UUID file in `UPLOAD_DIR` is deleted.
- **Upload limit enforced early:** a request whose `Content-Length` is over 10 MB is refused with `413` before anything is read, and the upload is read in chunks and stopped with `413` as soon as it passes 10 MB, so a large or lying upload never fills memory or disk. Uvicorn sets no body limit of its own.
- **Download safety:** PDF download endpoints require admin auth (`tdrs/T004`), verify path containment inside `UPLOAD_DIR`, send `Content-Type: application/pdf`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; object-src 'self'; script-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` (allowing inline browser PDF rendering while blocking scripts/framing), `Cross-Origin-Resource-Policy: same-origin`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and `Content-Disposition: inline` with strict `[A-Za-z0-9._-]` sanitized filenames, and never expose disk paths; `UPLOAD_DIR` is git-ignored.
- **Company checks on top-level commands:** commands such as `/devices/{id}/install` and `/shipments/{id}/transition` are not company-scoped in the URL, so their Service checks that the truck, driver and device all belong to the same company (`P003`, `P005`, `P006`).
- **Contract sync:** Any request/response change updates `/openapi.json` automatically and must be communicated to lumidren.
