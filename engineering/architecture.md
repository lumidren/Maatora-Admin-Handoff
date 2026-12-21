# Architecture

**Status: Accepted** (13 Dec 2026, lumidren and Omar). Owned by **Omar** (aligned with `P001`–`P014` and `T001`–`T009`). Update whenever an accepted PRD or TDR changes it.

## Layers and dependency rules

Four layers, one responsibility each. Each layer calls only the one below it (`T001`).

| # | Layer | Responsibility | Where |
| --- | --- | --- | --- |
| 1 | **Presentation** | Pages, layouts, components; shows data and collects input. | `frontend/src/pages`, `frontend/src/components` |
| 2 | **Actions / controllers** | Receive a request, validate its shape, enforce auth and Origin checks, call one service, shape the response. | Frontend: `frontend/src/api` (the only code that calls the server). Backend: FastAPI routes in `backend/app/actions/*_actions.py` (`T001`) |
| 3 | **Services** | Business rules from the PRDs: company isolation, double booking, status changes, edit conflicts, auto-subscriptions, delete/fault flows, archive and restore, activity logging. Each service is a class that receives its repository `Protocol`s and a `UnitOfWork` through its constructor (dependency injection) and ends transactions only through `UnitOfWork.commit()`/`rollback()` (`T002`, `T009`). | `backend/app/services/*_service.py`, wired in `services/container.py` |
| 4 | **Repositories** | One `Protocol` per area in `protocols.py`, implemented twice: `Postgres*Repository` (the only code that imports SQLAlchemy models or runs queries, `T002`) and `InMemory*Repository` (same behaviour in RAM, for unit tests). `REPO_BACKEND` picks one; `postgres` is the default. | `backend/app/repositories/protocols.py`, `postgres/`, `inmemory/` |

**Allowed:** presentation → actions; actions → services and validation; services → repository `Protocol`s; `Postgres*` repositories → the database session.

**Forbidden:** skipping a layer (a route calling a repository, a page calling `fetch`) and importing upward (a repository importing a service). A backend test (`backend/tests/unit/test_layers.py`) reads every import — including an explicit allowlist for `core/` submodules (for example, repositories may import `core.database` and `core.errors`, never `core.auth`) — and fails on a forbidden one, so the rule is enforced, not just written. It also fails if a service imports SQLAlchemy, a model or a concrete repository: only `services/container.py`, the composition root, may.

**Files are named by layer:** `truck_actions.py`, `truck_schemas.py`, `truck_service.py`, `repositories/postgres/truck.py` and `repositories/inmemory/truck.py`; on the frontend `trucks.api.ts`, `TrucksTab.tsx`.

### Figure 1 · Four layers, each calls only the one below

![Figure 1 · Four layers, each calls only the one below](figures/figure-1.svg)

## System diagram

### Figure 2 · The whole system on one machine

![Figure 2 · The whole system on one machine](figures/figure-2.svg)

**Two kinds of loading (`P008`, `P010`, `P011`, `T001`, `T005`; see Figure 4 below):**

- **On request:** the shipment lists (the main list and each company's Shipments tab) and the 7-day stats load when the screen opens and again only when the admin presses **Refresh**. There is no background polling, and the frontend `QueryClient` sets `refetchOnWindowFocus: false` and `refetchOnReconnect: false` so switching windows never triggers hidden reloads.
- **Live, every 30 seconds:** inside one **In Progress** shipment, the frontend calls `GET /api/v1/shipments/{id}/live` every 30 seconds while open (sending `X-Requested-With: fetch`; cookie-authenticated calls enforce `Sec-Fetch-Site: same-origin` when present and non-navigate `Sec-Fetch-Mode`, answering `403 BAD_ORIGIN` on violation). The API resolves the device through the truck's active installation (one device per truck, `P007`), returns `200` with `device: null` / `reading: null` if none is fitted (`P008`), or the latest reading recorded at or after `installation.created_at` (preventing cross-company leakage if a device moved) with `out_of_range` and `is_offline` (4 minutes without a reading, `P011`) computed on the server. Each call updates `live_view_visits` (pruned on sign-out and after 12 hours by the cleanup job); a new viewing writes one `live_data.opened` entry to `activity_log` (`T009`) when the call carries `?opened=true` **or** when more than 90 seconds passed since that admin's last call for that shipment in that session (`T005`). Automatic 30-second calls inside one viewing write no log entry and never extend sliding session expiry (`T004`). Polling stops on leave, non-`In Progress` (`409 NOT_IN_PROGRESS`), or `401`.

**Where readings come from:** Omar's sample generator in `backend/seed/` writes `telemetry_readings` rows (`Q7`: a new system, no EMQX broker now). If real devices are connected later, a worker writes to the same table and no endpoint changes.

## Folder structure

```text
backend/
  app/
    main.py                 entry point: creates the FastAPI app, mounts actions, Origin guard, error handler, lifespan cleanup thread
    cli.py                  backend admin command: create-admin, deactivate-admin, set-password, check-log-chain, clean-up (T008, T009)
    core/                   settings (pydantic-settings), database session, JWT and hashing, errors, logging
    actions/                layer 2: FastAPI routes, one *_actions.py per area
    schemas/                Pydantic request and response models (T007)
    services/               layer 3: one *_service.py per area; container.py wires them (DI)
    repositories/           layer 4: protocols.py, postgres/ (SQL), inmemory/ (RAM), one file per area
    models/                 SQLAlchemy models (T002)
  alembic/                  migrations run as DB owner via MIGRATION_DATABASE_URL (T002, T008, T009)
  seed/                     seed.py and the sample telemetry generator (T005, T008)
  tests/                    unit/ (in-memory, no DB, incl. test_layers.py) and integration/ (maatora_test, T008)
  pyproject.toml, uv.lock   exact backend versions (T001, T008)
frontend/
  src/
    main.tsx                entry point: router, query client, app shell
    pages/                  companies, shipments, stock, activity-log, sign-in
    components/ui/          shadcn/ui components restyled with our tokens (T006)
    components/             shared parts built from ui/ (design system components.md)
    api/                    layer 2: native fetch client typed against /openapi.json, TanStack Query hooks
    schemas/                Zod form schemas (T007)
    styles/tokens.css       the Tailwind @theme block (design system tokens.md)
  package.json              exact frontend versions (T001, T006, T007)
```

The areas are the same on both sides: auth, companies, contracts, subscriptions, trucks, drivers, devices, stock, purchases, shipments, live, alerts, activity. A task touches one area from `alembic/` up to `pages/`, built bottom-up: database → repository → schema → service → action → UI.

## Validation, authentication, errors and logging

- **Validation, three times (`T007`):** Zod in the form gives instant feedback; Pydantic in the action refuses any bad request before it reaches a service (`extra="forbid"`, spaces trimmed, Egyptian plates normalised for spaces/Arabic-Indic digits/letter variants, international phones parsed with `phonenumbers` defaulting to `EG` / `+20`, PDFs checked for `<= 10 MB` while streaming in (`413 FILE_TOO_LARGE`) and `%PDF-` magic bytes (`422 NOT_A_PDF`)); PostgreSQL constraints catch the rest, including concurrent saves (`T002`). Shared example inputs are tested by both pytest and Vitest.

- **Authentication & CSRF (`T004`):** `POST /api/v1/auth/login` sets an HS256 JWT (`sub`, `jti`, `iat`, `auth_time`, `exp`) in the `HttpOnly`, `SameSite=Lax` cookie `maatora_access_token`; `GET /api/v1/auth/me` restores admin identity on reload; authenticated responses send `Cache-Control: no-store`. Every protected route checks signature, 2-hour sliding idle expiry (excluding `/live` polls without `?opened=true`), 12-hour absolute cap (`auth_time`), `revoked_tokens`, `admin_users.is_active = true`, and `password_changed_at` (`auth_time < password_changed_at` → `401 SESSION_EXPIRED`, else `UNAUTHENTICATED`). Because Vite proxies `/api/v1`, no CORS is needed in development; instead, every `POST`/`PATCH`/`DELETE` checks `Origin` (or parsed `Referer` origin) against `FRONTEND_ORIGIN` (`403 BAD_ORIGIN`), and cookie-authenticated `/live` calls enforce `Sec-Fetch-Site: same-origin` (when present), non-navigate `Sec-Fetch-Mode`, and `X-Requested-With: fetch`. Failed logins run equal-time dummy Argon2id checks and lock an email in `sign_in_attempts` for 15 minutes after 5 wrong tries (`SELECT ... FOR UPDATE`). On sign-out or any `401`, the frontend calls `queryClient.clear()`. `Authorization: Bearer` is accepted only when `ALLOW_BEARER_AUTH=true` (tests). `JWT_SECRET_KEY` must be at least 32 bytes.
- **Errors & edit conflicts (`T002`, `T003`):** services raise named domain errors and end transactions through `UnitOfWork.commit()`/`rollback()`; PostgreSQL repositories call `session.flush()` inside `try/except IntegrityError` (never `commit()`) so `UniqueViolation` and `CheckViolation` map cleanly to domain errors. Every `PATCH` carries the record's `version` and returns `409 EDIT_CONFLICT` if stale. One handler returns `{ "error": { "code", "message", "details" } }` using the fixed OpenAPI error-code list (`401`, `403`, `404`, `405`, `409`, `413`, `422`, `500`).
- **Delete, fault & archiving (`P001`, `P003`, `P005`–`P009`, `T003`, `T009`):** Companies cannot be deleted (`PATCH` Inactive only). `DELETE` on a truck with an installed device is blocked with `409 DEVICE_INSTALLED` (`P005` rule 6). `DELETE` on a truck or driver sets `archived_at`/`archived_by`; if on a Planned or In Progress shipment, it returns `409 CONFIRM_REQUIRED` until confirmed with `?confirm=true`, leaving the record on the shipment with an **Archived** badge. **Report fault** (company Devices tab) calls `POST /api/v1/devices/{id}/mark-fault`, ending the installation, ending its subscription (`P004`), moving the device to Fault, and creating an alert (`P014`); `DELETE /api/v1/devices/{id}` in stock archives only an un-installed device (`409 DEVICE_INSTALLED` if installed). A daily FastAPI lifespan thread (holding a PostgreSQL advisory lock, also runnable via `app.cli clean-up`) permanently removes archived trucks/drivers with no history after 90 days.
- **Activity log & technical logs (`P013`, `T009`):** One append-only `activity_log` table records every admin action (including failed sign-ins, locks, old/new edit diffs, `live_data.opened` via `live_view_visits`, and 90-day removals) inside the same transaction as the change. The API connects as `maatora_app` (`INSERT`/`SELECT` only on `activity_log`), backed by a PostgreSQL immutability trigger (`UPDATE`/`DELETE`/`TRUNCATE` refused) and a SHA-256 hash chain (`prev_hash`, `hash` under an advisory lock, verifiable via `app.cli check-log-chain`). Technical request logs write method, path, status, duration, and admin ID to stdout without ever logging passwords, tokens, or cookies.

### Figure 3 · Life of one change: saving a truck

![Figure 3 · Life of one change: saving a truck](figures/figure-3.svg)

### Figure 4 · Two ways data loads

![Figure 4 · Two ways data loads](figures/figure-4.svg)

## Running locally and deploying

**Locally** (no Docker; `T001`, `T008`, `T009`): install PostgreSQL `18.6`, `uv 0.12.19` (manages Python `3.13.15`), and Node.js `24.11.1`; create `maatora_dev`, `maatora_test`, an owner role (`MIGRATION_DATABASE_URL`) and `maatora_app` (`DATABASE_URL`); copy `backend/.env.example` to `backend/.env`; from `backend/`, run `uv sync`, `uv run alembic upgrade head`, `uv run python seed/seed.py`, and `uv run uvicorn app.main:app --reload --port 8000` (manage admins via `uv run python -m app.cli`). From `frontend/`, run `npm ci` and `npm run dev` (port `5173`, proxying `/api/v1` to port `8000`). Run the telemetry generator in `backend/seed/` during demos.

**Hosting:** local machine only (`Q10`). No server deployment is planned for this release.

## Open points

- **Owner sign-off:** all 44 PRD questions are closed using team suggestions (`prds/ANSWERED-QUESTIONS.md`); the owner can still overrule the 9 questions added in the 12 Dec review, the 12-hour session cap (`P002`, `T004`), or `Q9` (video specs).
- **Database schema:** built by the team in `engineering/database.md` for the new system (`Q7`, 19 Dec 2026; no external schema from the owner).
