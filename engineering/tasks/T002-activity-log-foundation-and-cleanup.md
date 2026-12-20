# T002 · Activity log foundation, hash chain, and 90-day cleanup

Status: Done
Depends on: tasks/T001
Specs: P001, P013, tdrs/T001, tdrs/T002, tdrs/T007, tdrs/T008, tdrs/T009
Owner: Omar
Planned: 2026-12-12
Groomed: 2026-12-19

## What
Build the shared, append-only, immutable, SHA-256 hash-chained `activity_log` backend foundation — database table, `maatora_app` role grants, PostgreSQL immutability trigger, advisory-locked hash-chain writer, `app.cli check-log-chain`, and the 90-day permanent-removal cleanup engine (`app.cli clean-up` + daily FastAPI lifespan thread) — so every subsequent feature task (`tasks/T003`+) writes tamper-evident audit entries inside its own transaction. *(The authenticated `GET /api/v1/activity-log` endpoint and Activity log UI page live in `tasks/T008` once `tasks/T003` auth and `tasks/T004` companies exist.)*

## Why
`P013` and `tdrs/T009` require every admin action (including sign-ins, failed sign-ins, edits with old/new field diffs, live-data openings, and 90-day removals) to be written inside the same transaction as the change to one immutable, hash-chained `activity_log` table. Building this foundation immediately after `tasks/T001` lets `tasks/T003` (Admin sign-in) and every feature task after it log to the real PostgreSQL `18.6` immutable table from day one, and verifies the `maatora_app` role grants and immutability trigger early (`engineering/database.md`).

## How
1. Database:
   - Add an Alembic migration creating `activity_log` exactly as specified in `engineering/database.md`: `id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY`, `occurred_at timestamptz NOT NULL`, `admin_id bigint NULL`, `action text NOT NULL CHECK (action <> '')`, `record_type text NOT NULL CHECK (record_type <> '')`, `record_id text NOT NULL CHECK (record_id <> '')`, `company_id bigint NULL`, `details jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details) = 'object')`, `prev_hash char(64) NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{64}$')`, `hash char(64) NOT NULL CHECK (hash ~ '^[0-9a-f]{64}$')`, `CONSTRAINT activity_log_prev_hash_key UNIQUE (prev_hash)` (chain-fork backstop), with indexes `activity_log_occurred_at_idx (occurred_at DESC, id DESC)`, `activity_log_admin_idx (admin_id, occurred_at DESC)`, `activity_log_company_idx (company_id, occurred_at DESC)`, and `activity_log_action_idx (action, occurred_at DESC)`. *(FK constraints `activity_log_admin_fk` and `activity_log_company_fk` with `ON DELETE RESTRICT` are added in `tasks/T003` and `tasks/T004` when those tables are created.)*
   - In the same migration, create function `activity_log_refuse_change()` and statement-level trigger `activity_log_immutable` (`BEFORE UPDATE OR DELETE OR TRUNCATE ON activity_log FOR EACH STATEMENT`, `tdrs/T009`), and run `GRANT SELECT, INSERT ON activity_log TO maatora_app;` (no `UPDATE`, `DELETE`, or `TRUNCATE`).
   - Verify `backend/tests/conftest.py` test-reset helper disables the user trigger as `maatora_owner` (`TEST_MIGRATION_DATABASE_URL`), truncates user tables (excluding `alembic_version`), and re-enables the trigger inside a single transaction on `maatora_test` (`tdrs/T008`, `tdrs/T009`).
2. Repository:
   - Add `backend/app/models/activity_log.py` (`ActivityLog` SQLAlchemy `Mapped` model).
   - Add `backend/app/repositories/activity_repository.py`: acquires a dedicated PostgreSQL transaction-scoped advisory lock (`pg_advisory_xact_lock(ACTIVITY_LOG_LOCK_KEY)` using a distinct 64-bit integer constant `ACTIVITY_LOG_LOCK_KEY != CLEANUP_LOCK_KEY`), reads the latest row's `hash` (or 64-zero genesis hash if empty), inserts the new `ActivityLog` row via `session.flush()` (never `commit()`), and provides ordered streaming reads (`ORDER BY id ASC`) for `check-log-chain`.
   - Add `backend/app/repositories/cleanup_repository.py` providing transaction-scoped advisory-locked (`pg_try_advisory_xact_lock(CLEANUP_LOCK_KEY)`, or session lock wrapped in `try/finally: pg_advisory_unlock` using a distinct constant `CLEANUP_LOCK_KEY != ACTIVITY_LOG_LOCK_KEY` so locks can never collide or leak) cleanup hooks so archivable entities (`trucks`, `drivers` once created in `tasks/T005`+) register their 90-day-unused hard-delete queries cleanly.
3. Validation schema:
   - Add `backend/app/schemas/activity_schemas.py` defining typed internal entry payloads (`ActivityEntryCreate` with `action`, `record_type`, `record_id`, optional `admin_id`/`company_id`, `details` dict enforcing a unit-tested key denylist forbidding `password`, `password_hash`, `token`, and `jti`, plus helper for canonical `{field: {old, new}}` diff dicts excluding unchanged fields and normalizing `Decimal`/`date`/`datetime` values to strings per `P013` rule 5) and `ChainCheckResult` (`row_count`, `latest_hash`, `ok`, `first_invalid_id`) / `CleanupSummary`.
4. Service:
   - Add `backend/app/services/activity_service.py`:
     - Generate `occurred_at = datetime.now(timezone.utc)` explicitly in Python (microsecond precision matching PostgreSQL `timestamptz`) **before** `INSERT` (never relying on DB `DEFAULT now()`, since `UPDATE` is blocked by trigger).
     - Format `occurred_at_iso = dt.astimezone(timezone.utc).isoformat(timespec="microseconds")` identically on **both** write and `verify_log_chain()` (so non-UTC PostgreSQL session `TimeZone` settings like `Africa/Cairo` and `microsecond == 0` timestamps never cause false tamper alarms). Compute deterministic SHA-256 over a single canonical JSON array `json.dumps([prev_hash, occurred_at_iso, admin_id, action, record_type, record_id, company_id, normalized_details], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")` — eliminating variable-length concatenation boundary collisions, excluding `id` from the preimage so hash computation happens before `INSERT`, and keeping `Decimal`/date values normalized as strings so PostgreSQL `jsonb` round-trips identically on verify.
     - Expose `record_activity(...)` called inside callers' active transactions, and `verify_log_chain()` walking every row in `id ASC` order, checking `first_row.prev_hash == GENESIS_HASH`, `row.prev_hash == prev_row.hash`, and `row.hash == compute_hash(row)` — catching tampered or deleted rows without false-positive alarms on non-transactional PostgreSQL sequence gaps from rolled-back transactions (`P013` rule 8, `tdrs/T009`).
   - Add `backend/app/services/cleanup_service.py`: runs registered 90-day permanent removals (archived > 90 days with zero shipment/installation history; never removes shipments, installations, devices, companies, or log entries) under the cleanup advisory lock (`CLEANUP_LOCK_KEY`) and writes a `...removed_for_good` entry to `activity_log` per removed row (`P001` rule 5, `tdrs/T009`), plus provides housekeeping pruning hooks for expired operational working rows (`sign_in_attempts` in `tasks/T003` and `live_view_visits` in `tasks/T009`).
5. Action / controller:
   - Wire `check-log-chain` (read-only verification command printing `row_count` and `latest_hash` for external tip-truncation checks) and `clean-up` subcommands into `backend/app/cli.py` (`uv run python -m app.cli check-log-chain` / `clean-up`, `tdrs/T008`).
   - Wire FastAPI's `lifespan` in `backend/app/main.py` to run cleanup once on startup and then once every 24 hours on a stoppable background thread (joining cleanly on shutdown, and disabled when `ENABLE_CLEANUP_THREAD=false` in pytest so `TestClient` startup never contends with `conftest.py`'s `TRUNCATE`, `tdrs/T009`).
   - *(No HTTP endpoint yet — authenticated `GET /api/v1/activity-log` is built in `tasks/T008` once `tasks/T003` auth exists.)*
6. UI:
   - `N/A — backend infrastructure chore; the Activity log page (4th top-menu item, P013) is built in tasks/T008 after tasks/T003 (auth) and tasks/T004 (app shell).`

## Acceptance Criteria
- [x] Running `uv run alembic upgrade head` on PostgreSQL `18.6` (`maatora_test` and `maatora_dev`) creates `activity_log`, applies `maatora_app` grants, and installs the `FOR EACH STATEMENT` immutability trigger.
- [x] Automated pytest tests connected as `maatora_app` prove that `UPDATE`, `DELETE`, and `TRUNCATE` on `activity_log` all fail at the database level (`tdrs/T009`).
- [x] Automated pytest tests prove that a rolled-back Service transaction leaves zero `activity_log` rows and does **not** break `verify_log_chain()` on subsequent committed entries, while committed entries (including `Decimal`/date values round-tripped through PostgreSQL `jsonb`, `microsecond == 0` timestamps, and a PostgreSQL connection with `SET TIME ZONE 'Africa/Cairo'`) verify cleanly with canonical JSON-array hashing and reject forbidden secret keys in `details`.
- [x] `uv run python -m app.cli check-log-chain` exits `0` printing `row_count` and `latest_hash` on an intact chain and exits non-zero reporting the exact first tampered or missing-link entry after an owner-role test tampers with or deletes an old row (`tdrs/T009`).
- [x] `uv run python -m app.cli clean-up` runs safely under its advisory lock (overlapping call skips cleanly and releases the lock on error) and is wired into FastAPI's stoppable lifespan thread.
- [x] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app`, and `uv run pytest` (including `test_layers.py`) all exit `0`.

## Blockers
None.

## Open Questions
- 2026-12-12 · Where should the `activity_log` foundation live in the first 5 tasks? (Dedicated `tasks/T002` before Auth vs bundled inside Auth; Recommended: Dedicated `tasks/T002`) → Dedicated `tasks/T002` Activity Log + 90-day cleanup (`Omar`), followed by `tasks/T003` Admin Sign-In + CLI (`Omar`).
