# Maatora Admin Dashboard

The Maatora Admin Dashboard: one internal tool for Maatora staff to manage customer companies, their trucks, drivers and devices, shipments with 30-second live tracking, our own device stock, per-company 7-day stats, device alerts, and an immutable activity log.

Built specs first: PRDs, then TDRs, then architecture, database and design system, then skills, then code.

## Phase 1 hand-in (16 Dec 2026)

| Deliverable | Where | Status |
| --- | --- | --- |
| PRDs | [prds/](prds/) P001–P014 | Accepted |
| TDRs | [tdrs/](tdrs/) T001–T009 | Accepted |
| Architecture | [engineering/architecture.md](engineering/architecture.md) | Accepted |
| Database | [engineering/database.md](engineering/database.md) | Waiting for the owner's schema; we did not invent one |
| Design system | [engineering/design-system/](engineering/design-system/) | Accepted |
| Skills | [skills/](skills/) `/plan-task`, `/groom-task`, `/implement-task` | Done, tested with fresh agents |
| Tasks | [engineering/tasks/](engineering/tasks/) T001–T014 | T001 in progress (backend half done); T002–T014 blocked on the schema |

- **Questions for the owner and their answers:** [prds/OPEN-QUESTIONS.md](prds/OPEN-QUESTIONS.md), [prds/OWNER-ANSWERS.md](prds/OWNER-ANSWERS.md), and [prds/ANSWERED-QUESTIONS.md](prds/ANSWERED-QUESTIONS.md)

## Owners

The specs were split by area, as below. The build is split **by task, not by layer** (deck slide 4): whoever takes a task builds it bottom-up, from the database to the screen, with `/implement-task`. Who owns each task is in [engineering/tasks/README.md](engineering/tasks/README.md). During Phase 1 each person edits only their own specs; the other reviews them and flags changes.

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
  database.md            placeholder until the owner hands over his schema
  design-system/         tokens.md, usage.md, components.md
  tasks/                 README.md (one line per task), T001-*.md
skills/                  plan-task, groom-task, implement-task (editable source, SKILL.md each)
.claude/skills/          Claude Code mirror of skills/ (kept byte-for-byte identical)
backend/                 FastAPI app (app/main.py), alembic/, seed/, tests/ (once built)
frontend/                React + Vite app (src/main.tsx) (once built)
```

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

The backend uses **Dependency Injection + dual Repositories** (`REPO_BACKEND=inmemory|postgres`):

- **Repository contracts:** `backend/app/repositories/protocols.py` (10 `@runtime_checkable` `Protocol`s).
- **In-memory implementation (default):** `backend/app/repositories/inmemory/` — runs all 35 endpoints (`P002`–`P014`), CLI commands, and unit/API tests with **zero PostgreSQL required**.
- **PostgreSQL implementation:** `backend/app/repositories/postgres/` — matches the exact same `Protocol`s, ready to plug in once the owner's schema lands in `engineering/database.md` (zero changes in `app/services/` or `app/actions/`).
- **Composition root:** `backend/app/services/container.py` (`ServiceContainer`) + `backend/app/actions/deps.py`.

Run locally in-memory with pre-seeded demo data (no PostgreSQL needed):

```bash
cd backend
uv sync
REPO_BACKEND=inmemory \
SEED_DEMO_DATA=true \
JWT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')" \
uv run uvicorn app.main:app --reload --port 8000
```

*(Default demo admin when `SEED_DEMO_DATA=true`: `admin@maatora.com` / `DemoAdmin123!`, or override via `SEED_ADMIN_EMAIL`, `SEED_ADMIN_NAME`, `SEED_ADMIN_PASSWORD`.)*

Backend quality gate (from `backend/`, runs 100% in-memory):

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app seed tests
uv run pytest -v
```

Admin CLI (from `backend/`): `uv run python -m app.cli --help` (`create-admin`, `set-password`, `deactivate-admin`, `check-log-chain`, `clean-up`).

### 3. Frontend (`frontend/`, entry point `frontend/src/main.tsx`)

To be added in the UI half of `tasks/T001` (Node.js `24.11.1`, Vite on `http://localhost:5173`).

