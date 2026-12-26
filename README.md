# Maatora Admin Dashboard

The Maatora Admin Dashboard: one internal tool for Maatora staff to manage customer companies, their trucks, drivers and devices, shipments with 30-second live tracking, our own device stock, per-company 7-day stats, device alerts, and an immutable activity log.

Built specs first: PRDs, then TDRs, then architecture, database and design system, then skills, then code.

## Phase 2 hand-in (20 Dec 2026)

| Deliverable | Where | Status |
| --- | --- | --- |
| Working admin panel on a real database | [backend/](backend/) (FastAPI + PostgreSQL), [frontend/](frontend/) (React) | Done: every function runs against PostgreSQL, not mock data |
| Program entry points | `backend/app/main.py` (`app.main:app`) and `frontend/src/main.tsx` | Done |
| Tasks | [engineering/tasks/](engineering/tasks/) T001–T014 | All 14 Done, every acceptance check ticked |
| Database | [engineering/database.md](engineering/database.md), [ERD](engineering/figures/erd.svg), [backend/alembic/](backend/alembic/) | 17 tables built by the team for the new system (`Q7`), applied by 10 Alembic migrations |
| Demo data | [backend/seed/](backend/seed/) | Idempotent seed plus a sample live-telemetry generator |
| Quality gates | backend: ruff, mypy, pytest (195 passing: 109 with no database, 86 on PostgreSQL); frontend: tsc, ESLint, Prettier, Vitest (97 passing), `check:tokens` | All pass |

## Phase 1 hand-in (16 Dec 2026)

| Deliverable | Where | Status |
| --- | --- | --- |
| PRDs | [prds/](prds/) P001–P014 | Accepted |
| TDRs | [tdrs/](tdrs/) T001–T009 | Accepted |
| Architecture | [engineering/architecture.md](engineering/architecture.md) | Accepted |
| Design system | [engineering/design-system/](engineering/design-system/) | Accepted |
| Skills | [skills/](skills/) `/plan-task`, `/groom-task`, `/implement-task` | Done, tested with fresh agents |

- **Questions for the owner and their answers:** [prds/OPEN-QUESTIONS.md](prds/OPEN-QUESTIONS.md), [prds/OWNER-ANSWERS.md](prds/OWNER-ANSWERS.md), and [prds/ANSWERED-QUESTIONS.md](prds/ANSWERED-QUESTIONS.md)

## Owners

The specs were split by area, as below. The build is split **by task, not by layer** (deck slide 4): whoever takes a task builds it bottom-up, from the database to the screen, with `/implement-task`. Who owns each task is in [engineering/tasks/README.md](engineering/tasks/README.md).

| Area | Owner |
| --- | --- |
| UI, design system, company-side PRDs | lumidren |
| Backend, database, admin-side PRDs | Omar |

## Deadlines

| Phase | Date | Hand-in |
| --- | --- | --- |
| 1 | Wed 16 Dec 2026 | PRDs, TDRs, architecture, database, design system, three skills, one video |
| 2 | Sun 20 Dec 2026 | Working admin panel on a real database, code walkthrough, demo of every function |

## Repository

```
prds/                    P001–P014, OWNER-ANSWERS.md, OPEN-QUESTIONS.md, ANSWERED-QUESTIONS.md
tdrs/                    T001–T009 technical decisions, exact pinned versions
engineering/
  architecture.md        layers, dependency rules, system diagram
  database.md            17-table schema, rules and ERD (figures/erd.svg)
  design-system/         tokens.md, usage.md, components.md
  tasks/                 README.md (one line per task), T001-*.md … T014-*.md
  figures/               architecture figures 1–4 and the ERD
skills/                  plan-task, groom-task, implement-task (editable source, SKILL.md each)
.claude/skills/          Claude Code mirror of skills/ (kept byte-for-byte identical)
shared/fixtures/         plate and purchase rules run by both pytest and Vitest
backend/                 FastAPI app (app/main.py): actions → services → repositories → models,
                         repositories/protocols.py + postgres/ + inmemory/, services/container.py,
                         core/, alembic/, seed/, tests/unit/ (no DB), tests/integration/ (PostgreSQL)
frontend/                React + Vite app (src/main.tsx): pages/, components/ (ui/ = shadcn parts),
                         api/, schemas/, styles/ (tokens), test/
```

## Backend design: dependency injection, two repositories

Services never touch the database directly. Each service is a class that receives what it
needs through its constructor, and `backend/app/services/container.py` (the composition root)
does the wiring:

- `app/repositories/protocols.py` defines one `@runtime_checkable` `Protocol` per storage area
  (`AdminRepository`, `ActivityRepository`, `CompanyRepository`, `TruckRepository`,
  `DriverRepository`, `StockRepository`, `InstallationRepository`, `AlertRepository`,
  `ShipmentRepository`, `TelemetryRepository`, ...) plus `UnitOfWork` (`commit` / `rollback`).
- `app/repositories/postgres/` holds `Postgres*Repository` classes: the real SQL on one
  SQLAlchemy session, with every database guarantee kept (`FOR UPDATE` / `FOR SHARE` row
  locks, savepoints, the advisory lock on the activity-log hash chain, the least-privilege
  `maatora_app` role, the immutable `activity_log` trigger).
- `app/repositories/inmemory/` holds `InMemory*Repository` classes over one `InMemoryStore`
  with the same behaviour in RAM. Its unit of work snapshots the store, so a rollback really
  undoes the writes.
- `ServiceContainer.postgres(session)` and `ServiceContainer.in_memory(store)` build the same
  services on either side. FastAPI routes get it through `Depends(get_services)`
  (`app/actions/deps.py`), and the admin CLI opens one per command.

`REPO_BACKEND` in `backend/.env` picks the side: `postgres` (the default, the real database) or
`inmemory` (no PostgreSQL; `DATABASE_URL` can then be left out). The HTTP API is the same
either way. The in-memory data lives only as long as the process, so it serves the unit tests;
the demo and the videos run on PostgreSQL. `tests/unit/test_layers.py` checks the layers and that no service imports
SQLAlchemy, models or a concrete repository.

## Run

### 1. Local PostgreSQL 18.6 setup (one-time, no Docker)

Install PostgreSQL `18.6` locally, then create the owner role (used only by Alembic migrations and test resets), the least-privilege runtime role `maatora_app`, and the two databases (`maatora_dev`, `maatora_test`):

```sql
CREATE ROLE maatora_owner LOGIN PASSWORD '<owner-password>';
CREATE ROLE maatora_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '<app-password>';

CREATE DATABASE maatora_dev OWNER maatora_owner;
CREATE DATABASE maatora_test OWNER maatora_owner;
```

Connect to **each** of `maatora_dev` and `maatora_test` as a superuser and grant schema usage to `maatora_app`:

```sql
GRANT USAGE ON SCHEMA public TO maatora_app;
```

### 2. Backend (`backend/`, entry point `backend/app/main.py` / `app.main:app`)

Requires `uv 0.12.19` (installs/selects Python `3.13.15` via `backend/.python-version`).

```bash
cp backend/.env.example backend/.env   # fill in real DB passwords and a >=32-byte JWT_SECRET_KEY
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

After the first `alembic upgrade head` (on `maatora_dev` and `maatora_test`), grant read-only access on `alembic_version` to `maatora_app` as `maatora_owner` (or a superuser) so runtime/test checks can read the migration version without mutating it:

```sql
GRANT SELECT ON TABLE alembic_version TO maatora_app;
```

Demo seed & sample live telemetry (from `backend/`, idempotent; requires `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, and `SEED_ADMIN_FULL_NAME` in `backend/.env`):

```bash
uv run python seed/seed.py                          # base demo dataset (admin, companies, fleet, stock, shipments, telemetry)
uv run python seed/seed.py --extra-companies 26     # add 26 extra companies for pagination checks
uv run python seed/telemetry_generator.py --once    # write one fresh reading per active installed device
uv run python seed/telemetry_generator.py --interval 30  # continuous 30-second live telemetry loop (Ctrl+C to stop)
```

Backend quality gate (from `backend/`):

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app seed tests
uv run pytest tests/unit          # in-memory repositories, no PostgreSQL needed (seconds)
uv run pytest tests/integration   # real PostgreSQL on maatora_test (needs TEST_DATABASE_URL)
uv run pytest                     # both suites
```

Admin CLI (from `backend/`): `uv run python -m app.cli --help`.

### 3. Frontend (`frontend/`, entry point `frontend/src/main.tsx`)

Requires Node.js `24.11.1` (Vite dev server on `http://localhost:5173`, proxying `/api/v1` to `http://localhost:8000`). See [frontend/README.md](frontend/README.md) for full details.

```bash
cd frontend
npm ci
npm run dev
```

Frontend quality gate (from `frontend/`):

```bash
npm run check:tokens && npm run format:check && npm run lint && npm run typecheck && npm test && npm run build
```

