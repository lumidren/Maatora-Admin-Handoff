# Architecture

**Status: Accepted** (13 Dec 2026, lumidren and Omar). Owned by **Omar** (aligned with `P001`–`P014` and `T001`–`T009`). Update whenever an accepted PRD or TDR changes it.

## Layers and dependency rules

Four layers, one responsibility each. Each layer calls only the one below it (`T001`).

| # | Layer | Responsibility | Where |
| --- | --- | --- | --- |
| 1 | **Presentation** | Pages, layouts, components; shows data and collects input. | `frontend/src/pages`, `frontend/src/components` |
| 2 | **Actions / controllers** | Receive a request, validate its shape, enforce auth and Origin checks, call one service, shape the response. | Frontend: `frontend/src/api` (the only code that calls the server). Backend: FastAPI routes in `backend/app/actions/*_actions.py` (`T001`) |
| 3 | **Services** | Business rules from the PRDs: company isolation, double booking, status changes, edit conflicts, auto-subscriptions, delete/fault flows, archive and restore, activity logging. Services own `commit()`/`rollback()` (`T002`, `T009`). | `backend/app/services/*_service.py` |
| 4 | **Repositories** | The only code that imports SQLAlchemy models or runs queries (`T002`). | `backend/app/repositories/*_repository.py` |

**Allowed:** presentation → actions; actions → services and validation; services → repositories; repositories → the database session.

**Forbidden:** skipping a layer (a route calling a repository, a page calling `fetch`) and importing upward (a repository importing a service). A backend test (`backend/tests/test_layers.py`) reads every import — including an explicit allowlist for `core/` submodules (for example, repositories may import `core.database` and `core.errors`, never `core.auth`) — and fails on a forbidden one, so the rule is enforced, not just written.

**Files are named by layer:** `truck_actions.py`, `truck_schemas.py`, `truck_service.py`, `truck_repository.py`; on the frontend `trucks.api.ts`, `TrucksTab.tsx`.

### Figure 1 — Four-Layer Architecture & Enforced Import Boundaries

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "clusterBkg": "#F3F4F6", "clusterBorder": "#111111", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart TB
  classDef surface fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef muted fill:#F3F4F6,stroke:#374151,color:#000000,stroke-width:2px,font-weight:600
  classDef coreAllowed fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600
  classDef coreRestricted fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600
  classDef guard fill:#FEE2E2,stroke:#B91C1C,color:#000000,stroke-width:2px,font-weight:600

  subgraph fe ["Frontend (React 19 + TypeScript 6)"]
    L1["Layer 1: Presentation<br/>frontend/src/pages, components"]:::surface
    L2FE["Layer 2: Frontend Actions<br/>frontend/src/api (only fetch caller)"]:::muted
  end

  subgraph be ["Backend (FastAPI 0.168.0 + Python 3.13.15)"]
    L2BE["Layer 2: Backend Actions & CLI<br/>app/actions/*_actions.py, app/cli.py<br/>(auth, Pydantic schemas, HTTP responses)"]:::surface
    L3["Layer 3: Services<br/>app/services/*_service.py<br/>(PRD business rules, commit / rollback)"]:::surface
    L4["Layer 4: Repositories & Models<br/>app/repositories/*_repository.py, app/models/*<br/>(SQLAlchemy queries, flush only)"]:::muted
  end

  subgraph core ["Shared app/core/ (Allowlisted per Layer)"]
    CORE_AUTH["core.auth, core.logging<br/>(Layers 2-3 only)"]:::coreRestricted
    CORE_DB["core.database, core.errors, core.settings<br/>(Layers 2-4 allowlist)"]:::coreAllowed
  end

  GATE["Enforced statically by backend/tests/test_layers.py (AST check)"]:::guard

  L1 -->|"calls hooks"| L2FE
  L2FE -->|"HTTP /api/v1 JSON + multipart"| L2BE
  L2BE -->|"calls service"| L3
  L3 -->|"calls repo (DTOs only)"| L4

  L2BE --> CORE_AUTH
  L3 --> CORE_AUTH
  L2BE --> CORE_DB
  L3 --> CORE_DB
  L4 --> CORE_DB

  L2BE -.->|"FORBIDDEN: skip layer"| L4
  L3 -.->|"FORBIDDEN: import ORM models"| L4
  L4 -.->|"FORBIDDEN: upward / auth import"| CORE_AUTH

  linkStyle 9,10,11 stroke:#B91C1C,stroke-width:2.5px,color:#B91C1C
```

## System diagram

### Figure 2 — System Topology & Local Runtime Boundaries (`Q7`, `Q10`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "clusterBkg": "#F3F4F6", "clusterBorder": "#111111", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart LR
  classDef actor fill:#111111,stroke:#111111,color:#FFFFFF,stroke-width:2px,font-weight:700
  classDef surface fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef muted fill:#F3F4F6,stroke:#374151,color:#000000,stroke-width:2px,font-weight:600
  classDef db fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600
  classDef owner fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600

  admin(["Administrator Browser<br/>English-only UI, HttpOnly JWT cookie"]):::actor

  subgraph local ["Local Machine Demo Host (No Docker, Q10)"]
    fe["Frontend Dev Server<br/>React 19 + Vite 8, :5173<br/>Same-origin /api/v1 proxy + security headers"]:::surface
    api["Backend API (Uvicorn 0.56.0, :8000)<br/>FastAPI app.main:app<br/>3 ASGI middlewares + daily cleanup thread<br/>DB role: maatora_app"]:::surface
    db[("PostgreSQL 18.6<br/>maatora_dev (schema pending owner)<br/>Triggers + partial unique indexes")]:::db
    files[("Local UPLOAD_DIR<br/>UUID-named PDFs <= 10 MB<br/>(contracts & purchase receipts)")]:::muted

    subgraph ops ["Local Operations & Demo Scripts"]
      alembic["Alembic 1.20.1 Migrations<br/>DB role: maatora_owner<br/>(MIGRATION_DATABASE_URL)"]:::owner
      cli["Backend CLI (app.cli)<br/>create/deactivate-admin, set-password,<br/>check-log-chain, clean-up"]:::muted
      seed["Demo Seed & Telemetry Generator<br/>backend/seed/ (sample readings, Q7)"]:::muted
    end
  end

  admin -->|"HTTP :5173 (SameSite=Lax cookie)"| fe
  fe -->|"/api/v1 REST JSON + multipart"| api
  api -->|"Sync SQLAlchemy (1 tx / change)"| db
  api -->|"Streamed save & safe inline GET"| files
  alembic -->|"DDL, grants, immutability triggers"| db
  cli -->|"Admin & audit commands"| db
  seed -->|"Inserts demo rows + telemetry_readings"| db
```

**Two kinds of loading (`P008`, `P010`, `P011`, `T001`, `T005`):**

- **On request:** the shipment lists (the main list and each company's Shipments tab) and the 7-day stats load when the screen opens and again only when the admin presses **Refresh**. There is no background polling, and the frontend `QueryClient` sets `refetchOnWindowFocus: false` and `refetchOnReconnect: false` so switching windows never triggers hidden reloads.
- **Live, every 30 seconds:** inside one **In Progress** shipment, the frontend calls `GET /api/v1/shipments/{id}/live` every 30 seconds while open (sending `X-Requested-With: fetch`; cookie-authenticated calls enforce `Sec-Fetch-Site: same-origin` when present and non-navigate `Sec-Fetch-Mode`, answering `403 BAD_ORIGIN` on violation). The API resolves the device through the truck's active installation (one device per truck, `P007`), returns `200` with `device: null` / `reading: null` if none is fitted (`P008`), or the latest reading recorded at or after `installation.created_at` (preventing cross-company leakage if a device moved) with `out_of_range` and `is_offline` (4 minutes without a reading, `P011`) computed on the server. Each call updates `live_view_visits` (pruned on sign-out and after 12 hours by the cleanup job); a new viewing writes one `live_data.opened` entry to `activity_log` (`T009`) when the call carries `?opened=true` **or** when more than 90 seconds passed since that admin's last call for that shipment in that session (`T005`). Automatic 30-second calls inside one viewing write no log entry and never extend sliding session expiry (`T004`). Polling stops on leave, non-`In Progress` (`409 NOT_IN_PROGRESS`), or `401`.

**Where readings come from:** Omar's sample generator in `backend/seed/` writes `telemetry_readings` rows (`Q7`: a new system, no EMQX broker now). If real devices are connected later, a worker writes to the same table and no endpoint changes.

### Figure 3 — On-Request Refresh vs. 30-Second Live Polling & Viewing Audit (`P008`, `P010`, `P011`, `T005`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "actorBkg": "#111111", "actorBorder": "#111111", "actorTextColor": "#FFFFFF", "actorLineColor": "#111111", "signalColor": "#111111", "signalTextColor": "#000000", "labelBoxBkgColor": "#111111", "labelBoxBorderColor": "#111111", "labelTextColor": "#FFFFFF", "loopTextColor": "#000000", "noteBkgColor": "#FFFFFF", "noteBorderColor": "#111111", "noteTextColor": "#000000", "textColor": "#000000", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
sequenceDiagram
  autonumber
  participant UI as Frontend (TanStack Query)
  participant API as FastAPI Backend
  participant DB as PostgreSQL 18.6

  rect rgb(241, 245, 249)
    Note over UI,DB: Mode A — On-Request Only (Shipment Lists & 7-Day Stats)
    UI->>API: GET /api/v1/shipments or /companies/{id}/activity
    API->>DB: Read scoped rows / 7-day Cairo window
    DB-->>API: Rows / stats
    API-->>UI: 200 OK (no polling, focus and reconnect refetch disabled)
    Note over UI: Changes only when admin clicks Refresh
  end

  rect rgb(220, 252, 231)
    Note over UI,DB: Mode B — Open In Progress Shipment (30s Polling + Audit)
    UI->>API: GET /api/v1/shipments/{id}/live?opened=true (X-Requested-With: fetch)
    API->>API: Verify auth + Sec-Fetch-Site/Mode (refreshes sliding JWT)
    API->>DB: Verify status=in_progress, load active installation & reading >= installation.created_at
    API->>DB: Upsert live_view_visits + INSERT activity_log (live_data.opened)
    DB-->>API: Latest reading (or null)
    API->>API: Compute out_of_range & is_offline (4m)
    API-->>UI: 200 OK (or device: null if no device fitted)
  end

  rect rgb(254, 243, 199)
    Note over UI,DB: Automatic 30-Second Polls (Same Viewing)
    loop Every 30s while open (stops on leave, 409 NOT_IN_PROGRESS, or 401)
      UI->>API: GET /api/v1/shipments/{id}/live (no ?opened=true, X-Requested-With: fetch)
      API->>API: Verify auth + Sec-Fetch-Site/Mode (does NOT extend 2h sliding JWT)
      API->>DB: Check live_view_visits gap (<= 90s updates timestamp only, > 90s logs live_data.opened)
      DB-->>API: Latest reading (or null)
      API->>API: Compute out_of_range, is_offline (4m) & warnings
      API-->>UI: 200 OK
    end
  end
```

## Folder structure

```text
backend/
  app/
    main.py                 entry point: creates the FastAPI app, mounts actions, Origin guard, error handler, lifespan cleanup thread
    cli.py                  backend admin command: create-admin, deactivate-admin, set-password, check-log-chain, clean-up (T008, T009)
    core/                   settings (pydantic-settings), database session, JWT and hashing, errors, logging
    actions/                layer 2: FastAPI routes, one *_actions.py per area
    schemas/                Pydantic request and response models (T007)
    services/               layer 3: one *_service.py per area
    repositories/           layer 4: one *_repository.py per area
    models/                 SQLAlchemy models (T002)
  alembic/                  migrations run as DB owner via MIGRATION_DATABASE_URL (T002, T008, T009)
  seed/                     seed.py and the sample telemetry generator (T005, T008)
  tests/                    pytest against maatora_test (T008), including test_layers.py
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

### Figure 4 — Bottom-Up Vertical-Slice Build Order (Example: Trucks Feature)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart LR
  classDef step fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef db fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600
  classDef ui fill:#DBEAFE,stroke:#1D4ED8,color:#000000,stroke-width:2px,font-weight:600

  S1["1. Database<br/>alembic/versions/<br/>table, indexes, grants"]:::db
  S2["2. Repository<br/>models/truck.py<br/>repositories/truck_repository.py"]:::step
  S3["3. Schemas<br/>schemas/truck_schemas.py<br/>frontend/src/schemas/truck.schema.ts"]:::step
  S4["4. Service<br/>services/truck_service.py<br/>rules, tx, activity_log"]:::step
  S5["5. Actions & API<br/>actions/truck_actions.py<br/>frontend/src/api/trucks.api.ts"]:::step
  S6["6. UI & Tests<br/>components/TrucksTab.tsx<br/>pytest + Vitest + check:tokens"]:::ui

  S1 --> S2 --> S3 --> S4 --> S5 --> S6
```

## Validation, authentication, errors and logging

- **Validation, three times (`T007`):** Zod in the form gives instant feedback; Pydantic in the action refuses any bad request before it reaches a service (`extra="forbid"`, spaces trimmed, Egyptian plates normalised for spaces/Arabic-Indic digits/letter variants, international phones parsed with `phonenumbers` defaulting to `EG` / `+20`, PDFs checked for `<= 10 MB` while streaming in (`413 FILE_TOO_LARGE`) and `%PDF-` magic bytes (`422 NOT_A_PDF`)); PostgreSQL constraints catch the rest, including concurrent saves (`T002`). Shared example inputs are tested by both pytest and Vitest.

### Figure 5 — Three-Layer Defense-in-Depth Validation (`T007`, `T002`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart LR
  classDef surface fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef db fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600
  classDef fix fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600

  V1["1. Browser Form (UX)<br/>Zod 4.6.7 + react-hook-form<br/>Instant field feedback<br/>Maps API 422 details to inputs"]:::surface
  V2["2. FastAPI Actions (Single Source of Truth)<br/>Pydantic 2.14.4 extra=forbid, trim, Bidi strip<br/>phonenumbers (EG) + email-validator + plate normalizer<br/>Streamed PDF <= 10 MB (413) & %PDF- + application/pdf (422)"]:::surface
  V3["3. PostgreSQL 18.6 (Concurrency & Integrity)<br/>Partial unique indexes (plates, phones, bookings)<br/>Composite company FKs, CHECK bounds<br/>SELECT ... FOR UPDATE row locks"]:::db
  FIX["Shared JSON Valid/Invalid Fixtures<br/>Run by both Vitest & pytest (prevents drift)"]:::fix

  V1 -->|"JSON / multipart"| V2 -->|"Validated DTO"| V3
  FIX -.->|"verifies"| V1
  FIX -.->|"verifies"| V2
```

- **Authentication & CSRF (`T004`):** `POST /api/v1/auth/login` sets an HS256 JWT (`sub`, `jti`, `iat`, `auth_time`, `exp`) in the `HttpOnly`, `SameSite=Lax` cookie `maatora_access_token`; `GET /api/v1/auth/me` restores admin identity on reload; authenticated responses send `Cache-Control: no-store`. Every protected route checks signature, 2-hour sliding idle expiry (excluding `/live` polls without `?opened=true`), 12-hour absolute cap (`auth_time`), `revoked_tokens`, `admin_users.is_active = true`, and `password_changed_at` (`auth_time < password_changed_at` → `401 SESSION_EXPIRED`, else `UNAUTHENTICATED`). Because Vite proxies `/api/v1`, no CORS is needed in development; instead, every `POST`/`PATCH`/`DELETE` checks `Origin` (or parsed `Referer` origin) against `FRONTEND_ORIGIN` (`403 BAD_ORIGIN`), and cookie-authenticated `/live` calls enforce `Sec-Fetch-Site: same-origin` (when present), non-navigate `Sec-Fetch-Mode`, and `X-Requested-With: fetch`. Failed logins run equal-time dummy Argon2id checks and lock an email in `sign_in_attempts` for 15 minutes after 5 wrong tries (`SELECT ... FOR UPDATE`). On sign-out or any `401`, the frontend calls `queryClient.clear()`. `Authorization: Bearer` is accepted only when `ALLOW_BEARER_AUTH=true` (tests). `JWT_SECRET_KEY` must be at least 32 bytes.

### Figure 6 — Ordered ASGI Security Pipeline, Auth & Session Lifecycle (`T003`, `T004`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "clusterBkg": "#F3F4F6", "clusterBorder": "#111111", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart TB
  classDef surface fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef warn fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600
  classDef reject fill:#FEE2E2,stroke:#B91C1C,color:#000000,stroke-width:2px,font-weight:600
  classDef ok fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600

  REQ["Incoming HTTP Request"]:::surface

  subgraph mw ["Ordered ASGI Middlewares (Outermost -> Innermost)"]
    M1["1. SecurityHeadersAndLoggingMiddleware<br/>X-Frame-Options: DENY, nosniff, no-referrer<br/>Default CSP (preserves PDF object-src self)<br/>JSON-lines stdout log (no cookies/tokens)"]:::surface
    M2["2. CsrfOriginMiddleware<br/>POST/PATCH/DELETE: exact Origin (or parsed Referer if Origin missing) == FRONTEND_ORIGIN"]:::warn
    M3["3. BodySizeAndUploadAuthMiddleware (Pre-Multipart)<br/>Upload routes: require auth cookie (or Bearer in tests) before reading body<br/>Limits: 1 MB JSON / 10 MB + 64 KB upload (Content-Length + chunk stream)"]:::warn
  end

  R403["403 BAD_ORIGIN"]:::reject
  R401PRE["401 UNAUTHENTICATED"]:::reject
  R413["413 FILE_TOO_LARGE"]:::reject

  subgraph auth ["Route Auth Dependency (require_admin) & Login Guard"]
    LOGIN["POST /api/v1/auth/login<br/>SELECT ... FOR UPDATE on sign_in_attempts<br/>Equal-time Argon2id (dummy hash on unknown/locked/inactive)<br/>5 consecutive fails -> 15m lock | Success -> HttpOnly JWT cookie"]:::surface
    CHECK["Protected Route Check (Cache-Control: no-store)<br/>1. Verify HS256 JWT + 2h sliding exp + 12h auth_time cap<br/>2. Reject if jti in revoked_tokens<br/>3. Reject if admin_users.is_active = false<br/>4. Reject if auth_time < password_changed_at (401 SESSION_EXPIRED)"]:::ok
    LOGOUT["POST /api/v1/auth/logout<br/>Insert jti into revoked_tokens (expires_at = auth_time + 12h)<br/>Clear cookie + Frontend calls queryClient.clear()"]:::warn
    R401["401 SESSION_EXPIRED / UNAUTHENTICATED<br/>Frontend calls queryClient.clear() & redirects to /sign-in"]:::reject
  end

  REQ --> M1 --> M2
  M2 -->|"mismatch"| R403
  M2 -->|"valid"| M3
  M3 -->|"upload without cookie (or Bearer in tests)"| R401PRE
  M3 -->|"over limit"| R413
  M3 -->|"within limit"| CHECK
  M3 -->|"login path"| LOGIN
  CHECK -->|"POST /auth/logout"| LOGOUT
  CHECK -->|"expired / revoked / inactive"| R401
```

- **Errors & edit conflicts (`T002`, `T003`):** services raise named domain errors and own `commit()`/`rollback()`; repositories call `session.flush()` inside `try/except IntegrityError` (never `commit()`) so `UniqueViolation` and `CheckViolation` map cleanly to domain errors. Every `PATCH` carries the record's `version` and returns `409 EDIT_CONFLICT` if stale. One handler returns `{ "error": { "code", "message", "details" } }` using the fixed OpenAPI error-code list (`401`, `403`, `404`, `405`, `409`, `413`, `422`, `500`).
- **Delete, fault & archiving (`P001`, `P003`, `P005`–`P009`, `T003`, `T009`):** Companies cannot be deleted (`PATCH` Inactive only). `DELETE` on a truck with an installed device is blocked with `409 DEVICE_INSTALLED` (`P005` rule 6). `DELETE` on a truck or driver sets `archived_at`/`archived_by`; if on a Planned or In Progress shipment, it returns `409 CONFIRM_REQUIRED` until confirmed with `?confirm=true`, leaving the record on the shipment with an **Archived** badge. **Report fault** (company Devices tab) calls `POST /api/v1/devices/{id}/mark-fault`, ending the installation, ending its subscription (`P004`), moving the device to Fault, and creating an alert (`P014`); `DELETE /api/v1/devices/{id}` in stock archives only an un-installed device (`409 DEVICE_INSTALLED` if installed). A daily FastAPI lifespan thread (holding a PostgreSQL advisory lock, also runnable via `app.cli clean-up`) permanently removes archived trucks/drivers with no history after 90 days.
- **Activity log & technical logs (`P013`, `T009`):** One append-only `activity_log` table records every admin action (including failed sign-ins, locks, old/new edit diffs, `live_data.opened` via `live_view_visits`, and 90-day removals) inside the same transaction as the change. The API connects as `maatora_app` (`INSERT`/`SELECT` only on `activity_log`), backed by a PostgreSQL immutability trigger (`UPDATE`/`DELETE`/`TRUNCATE` refused) and a SHA-256 hash chain (`prev_hash`, `hash` under an advisory lock, verifiable via `app.cli check-log-chain`). Technical request logs write method, path, status, duration, and admin ID to stdout without ever logging passwords, tokens, or cookies.

### Figure 7 — Atomic Mutations, Optimistic Locking & Tamper-Evident Activity Log (`T002`, `T003`, `T009`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "clusterBkg": "#F3F4F6", "clusterBorder": "#111111", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart LR
  classDef surface fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef db fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600
  classDef reject fill:#FEE2E2,stroke:#B91C1C,color:#000000,stroke-width:2px,font-weight:600
  classDef warn fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600

  subgraph tx ["Single PostgreSQL Transaction (Owned by Service)"]
    SVC["Service Method<br/>Checks business rules & version"]:::surface
    REPO["Repository.flush()<br/>Catches IntegrityError only"]:::surface
    LOG["activity_service.record_activity()<br/>1. Acquire PG advisory lock<br/>2. Read latest hash -> prev_hash<br/>3. Compute SHA-256(fields + prev_hash)<br/>4. INSERT activity_log (old/new diff)"]:::db
    COMMIT["session.commit()"]:::db
    ROLLBACK["session.rollback()<br/>(zero log rows persisted)"]:::reject
  end

  ERR["Global Exception Handler<br/>Fixed 16-code JSON envelope<br/>(strips 422 input, hides 500 tracebacks)"]:::reject

  subgraph imm ["3-Layer Log Immutability"]
    L1["1. Role Grant: maatora_app has INSERT + SELECT only"]:::warn
    L2["2. Trigger: FOR EACH STATEMENT blocks UPDATE/DELETE/TRUNCATE"]:::warn
    L3["3. Hash Chain: app.cli check-log-chain detects any owner tamper/gap"]:::warn
  end

  SVC --> REPO
  SVC -->|"rule / stale version -> 409"| ROLLBACK
  REPO -->|"IntegrityError -> 409 / 422"| ROLLBACK
  ROLLBACK --> ERR
  REPO -->|"flushed OK"| LOG --> COMMIT
  COMMIT -->|"persisted log row protected by"| imm
```

### Figure 8 — Delete, Report Fault & 90-Day Archiving Rules (`P001`, `P003`, `P005`–`P009`, `P014`, `T009`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart LR
  classDef surface fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600
  classDef warn fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600
  classDef reject fill:#FEE2E2,stroke:#B91C1C,color:#000000,stroke-width:2px,font-weight:600
  classDef ok fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600

  CO["Company (No DELETE)"]:::surface -->|"PATCH is_active=false"| CO_INACT["Inactive<br/>(blocks new Planned only)"]:::warn

  TD["Truck / Driver DELETE"]:::surface --> TD_DEV{"Truck with<br/>installed device?"}:::warn
  TD_DEV -->|"Yes"| E_DEV["409 DEVICE_INSTALLED"]:::reject
  TD_DEV -->|"No (or Driver)"| TD_BUSY{"On Planned or<br/>In Progress shipment?"}:::warn
  TD_BUSY -->|"Yes, no ?confirm=true"| E_CONF["409 CONFIRM_REQUIRED"]:::reject
  TD_BUSY -->|"No, or ?confirm=true"| ARCH["Set archived_at / archived_by<br/>(Restorable via /restore)"]:::surface
  ARCH --> CLEAN["Daily Lifespan Thread / app.cli clean-up<br/>(Advisory-locked)"]:::warn
  CLEAN -->|"Unused > 90 days"| PURGE["Hard DELETE + log removed_for_good"]:::reject
  CLEAN -->|"Unused <= 90 days or has history"| KEEP["Kept Archived (forever if history)"]:::ok

  RF["Report fault / Mark installed device Fault<br/>POST /api/v1/devices/{id}/mark-fault"]:::surface --> FAULT["End installation & subscription<br/>Move to Fault devices<br/>Open company Alert (P014)"]:::warn
  FAULT -->|"Mark repaired"| STOCK["Back to In stock + Alert Resolved"]:::ok
  FAULT -->|"Archive (Stock DELETE)"| D_ARCH

  DS["Stock: DELETE /api/v1/devices/{id}"]:::surface -->|"Installed?"| E_DEV2["409 DEVICE_INSTALLED"]:::reject
  DS -->|"Not installed"| D_ARCH["Archived (never hard-deleted; restorable via /restore)<br/>Alert Resolved if Fault; ID/serial never reused"]:::surface
```

## Running locally and deploying

**Locally** (no Docker; `T001`, `T008`, `T009`): install PostgreSQL `18.6`, `uv 0.12.19` (manages Python `3.13.15`), and Node.js `24.11.1`; create `maatora_dev`, `maatora_test`, an owner role (`MIGRATION_DATABASE_URL`) and `maatora_app` (`DATABASE_URL`); copy `backend/.env.example` to `backend/.env`; from `backend/`, run `uv sync`, `uv run alembic upgrade head`, `uv run python seed/seed.py`, and `uv run uvicorn app.main:app --reload --port 8000` (manage admins via `uv run python -m app.cli`). From `frontend/`, run `npm ci` and `npm run dev` (port `5173`, proxying `/api/v1` to port `8000`). Run the telemetry generator in `backend/seed/` during demos.

**Hosting:** local machine only (`Q10`). No server deployment is planned for this release.

### Figure 9 — Local Dual-Role PostgreSQL 18.6 & Dev/Test Isolation (`T008`, `T009`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#FFFFFF", "primaryColor": "#FFFFFF", "primaryTextColor": "#000000", "primaryBorderColor": "#111111", "lineColor": "#111111", "textColor": "#000000", "edgeLabelBackground": "#FFFFFF", "clusterBkg": "#F3F4F6", "clusterBorder": "#111111", "fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px"}}}%%
flowchart LR
  classDef owner fill:#FEF3C7,stroke:#92400E,color:#000000,stroke-width:2px,font-weight:600
  classDef app fill:#DCFCE7,stroke:#0E7A43,color:#000000,stroke-width:2px,font-weight:600
  classDef db fill:#FFFFFF,stroke:#111111,color:#000000,stroke-width:2px,font-weight:600

  subgraph env ["backend/.env (Git-Ignored)"]
    M_DEV["MIGRATION_DATABASE_URL<br/>role: maatora_owner"]:::owner
    A_DEV["DATABASE_URL<br/>role: maatora_app"]:::app
    M_TEST["TEST_MIGRATION_DATABASE_URL<br/>role: maatora_owner"]:::owner
    A_TEST["TEST_DATABASE_URL<br/>role: maatora_app"]:::app
  end

  subgraph dev ["Local Development"]
    ALEMBIC["alembic upgrade head"]:::owner
    API["FastAPI app.main:app<br/>(Settings never reads MIGRATION URL)"]:::app
    DB_DEV[("PostgreSQL 18.6<br/>maatora_dev")]:::db
  end

  subgraph test ["Pytest Suite (conftest.py asserts db == maatora_test)"]
    RESET["Session migrate + per-test reset<br/>(disables/re-enables log trigger in 1 tx)"]:::owner
    PYTEST["pytest + TestClient<br/>(tmp_path UPLOAD_DIR)"]:::app
    DB_TEST[("PostgreSQL 18.6<br/>maatora_test")]:::db
  end

  M_DEV --> ALEMBIC --> DB_DEV
  A_DEV --> API --> DB_DEV
  M_TEST --> RESET --> DB_TEST
  A_TEST --> PYTEST --> DB_TEST
```

## Open points

- **Owner sign-off:** all 44 PRD questions are closed using team suggestions (`prds/ANSWERED-QUESTIONS.md`); the owner can still overrule the 9 questions added in the 12 Dec review, the 12-hour session cap (`P002`, `T004`), or `Q9` (video specs).
- **Owner database schema:** if the owner sends a schema, `engineering/database.md` is checked against it.
