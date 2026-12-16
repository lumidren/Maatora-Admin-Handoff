# T008 — Testing, lint, local run

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend). 

## Decision

- **Backend tests:** pytest `9.2.0` + httpx `0.29.0` (FastAPI `TestClient`) against a dedicated local PostgreSQL `18.6` database (`maatora_test`)
- **Backend lint & format:** Ruff `0.17.7` (`ruff check` + `ruff format --check`)
- **Backend type check:** mypy `2.4.1`
- **Frontend checks:** the tools pinned in `tdrs/T001` — `tsc --noEmit`, ESLint, Prettier and Vitest — plus `npm run check:tokens` (`engineering/design-system/usage.md`), run from `frontend/`
- **Env & local run (no Docker):** uv `0.12.19` managing `backend/.venv` pinned to Python `3.13.15` (`backend/uv.lock`) + native local PostgreSQL `18.6` (Linux `apt`, macOS Homebrew, or Windows EDB installer) + Node.js `24.11.1` for the frontend (`tdrs/T001`)

## Why

- **pytest `9.2.0` + real PostgreSQL `maatora_test` *(vs SQLite mocks)*:** Proves real DB persistence (`P001`), JWT revocation/expiry (`P002`), company isolation (`P003`), concurrent double-booking (`P005`/`P006`/`P008`), partial unique indexes (`P007`), purchase-quantity row locking (`P009`), `numeric(12,2)` totals (`P004`) and that the activity log can't be changed (`P013`, `tdrs/T009`) — SQLite silently hides PostgreSQL constraint bugs.
- **httpx `0.29.0`:** Official client backing FastAPI's `TestClient` for full Action → Service → Repository integration tests.
- **Ruff `0.17.7` *(vs flake8 + black + isort)*:** One fast binary for linting and formatting with zero conflicting configs.
- **mypy `2.4.1` *(vs untyped Python)*:** Catches layer, schema and SQLAlchemy `Mapped` mismatches before code runs.
- **uv `0.12.19` + native PostgreSQL *(vs Docker Compose / system `pip`)*:** Works identically on lumidren's laptop (no Docker), auto-installs exact Python `3.13.15` into `backend/.venv`, and avoids system-Python conflicts.
- **Frontend checks in the same gate:** half the code is the UI; a gate that only checks the backend would let type errors and broken forms through.

## Consequences

- **Setup on any machine:** Install PostgreSQL `18.6`, `uv 0.12.19` and Node.js `24.11.1` → create `maatora_dev` and `maatora_test`, plus two database roles: an owner role that runs migrations, and `maatora_app`, which the API uses and which can only insert into and read the activity log (`tdrs/T009`) → copy `backend/.env.example` to `backend/.env` and fill in `DATABASE_URL` (as `maatora_app`) and `MIGRATION_DATABASE_URL` (as the owner, read only by Alembic) → from `backend/`, run `uv sync`, `uv run alembic upgrade head` and `uv run python seed/seed.py` (idempotent seed creating initial admins `P002`, demo fleet/stock/shipments and sample `telemetry_readings` `P001`/`tdrs/T005`) → from `frontend/`, run `npm ci`.
- **Seed lives in `backend/seed/`:** so it runs from `backend/` like everything else and keeps `backend/` self-contained (`tdrs/T001`). The initial admins' emails and passwords come from `backend/.env`, never from the repo.
- **Backend admin command (from `backend/`):** `uv run python -m app.cli` with `create-admin` and `deactivate-admin` (`P002` rule 9; there is no admin screen), `set-password` (refuses passwords that break `P002` rule 11), `check-log-chain` (`P013` rule 8, strictly read-only) and `clean-up` (the 90-day removal, run by hand, `tdrs/T009`). Admin-mutation commands (`create-admin`, `deactivate-admin`, `set-password`) write to the activity log with `admin_id = NULL`, and `clean-up` writes one `…removed_for_good` entry per removed record; `check-log-chain` never writes to the log.
- **Matching laptops:** lumidren's laptop currently has PostgreSQL `17.12` (a portable install), so it must move to `18.6` before Phase 2 coding starts, so that both laptops and the tests run the same version.
- **Daily commands, backend (from `backend/`):** run with `uv run uvicorn app.main:app --reload --port 8000`; quality gate: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app`, `uv run pytest`.
- **Daily commands, frontend (from `frontend/`):** run with `npm run dev` (Vite on `http://localhost:5173`, proxying `/api/v1`, `tdrs/T001`); quality gate: `npx tsc --noEmit`, `npx eslint .`, `npx prettier --check .`, `npx vitest run`, `npm run check:tokens` (`engineering/design-system/usage.md`).
- **Windows PowerShell:** the gates above are separate commands. Bash and PowerShell 7 can chain them with `&&`; Windows PowerShell 5.1 can't, so run them one after another there.
- **Test isolation:** Run Alembic once per test session on `maatora_test`, empty every table between tests as the owner role, which disables the activity-log trigger for that reset only and turns it back on in the same transaction (`tdrs/T009`), so real two-connection `P008` concurrency tests commit and isolate cleanly; run the API under test as `maatora_app`, so the log's protection is tested exactly as it runs; override `UPLOAD_DIR` with pytest's `tmp_path` (`P004`/`P009`), and never touch `maatora_dev`.
