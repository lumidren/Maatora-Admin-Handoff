# T002 — Database and ORM

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend). Updated after review: added Cairo-time days, one device per truck and the edit `version` column.

## Decision

- **Database:** PostgreSQL `18.6` (native local install; no Docker)
- **ORM:** SQLAlchemy `2.1.10` (synchronous `DeclarativeBase`, typed `Mapped` models, `pool_pre_ping=True`)
- **Driver & URL:** psycopg `3.3.10` (`psycopg[binary]==3.3.10`) with explicit `postgresql+psycopg://` connection URLs
- **Migrations:** Alembic `1.20.1` (stored in `backend/alembic/`)

## Why

- **PostgreSQL `18.6` *(vs MySQL/NoSQL)*:** Full ACID transactions plus partial unique indexes (one active install per device `P007`/`P009`; no double-booked truck/driver `P005`/`P006`/`P008`), composite FKs (company isolation `P003`/`P008`), `CHECK` constraints (Draft/temp/time bounds `P008`), `SELECT ... FOR UPDATE` (purchase quantity limits `P009`), `timestamptz`, and `numeric(12,2)` money (`P004`, `P009`).
- **SQLAlchemy `2.1.10` sync *(vs async ORM or raw SQL)*:** Typed ORM keeps repositories safe and maintainable, while sync mode eliminates async session bugs (`MissingGreenlet`, detached loads) with zero downside for internal admin traffic.
- **psycopg[binary] `3.3.10` *(vs `psycopg2`)*:** Modern official PostgreSQL driver shipping prebuilt wheels — no local C compiler or `libpq` dev headers needed on either laptop.
- **Alembic `1.20.1` *(vs manual SQL)*:** Keeps every schema change versioned and repeatable across both local dev and test databases.

## Consequences

- **Layer & handler rules:** Only Repository modules import SQLAlchemy models or run queries; Services own transaction boundaries; FastAPI routes use standard `def` so DB calls run safely in FastAPI's threadpool (the four layers are named in `tdrs/T001`).
- **Constraint translation:** PostgreSQL `UniqueViolation` and `CheckViolation` errors must be translated into clean `409 Conflict` / `422` domain errors (`tdrs/T003`), never raw `500` responses.
- **Connection & migrations:** Always use `postgresql+psycopg://` (plain `postgresql://` defaults to missing `psycopg2`), and ship every schema change as an Alembic migration in `backend/alembic/` — never manual `ALTER TABLE`.
- **Partial unique indexes:** `WHERE archived_at IS NULL` for one active truck per normalised plate in any company (`P005`, normalising in `tdrs/T007`) and one active driver per phone per company (`P006`); `WHERE removed_on IS NULL` for one active installation per device (`P007`, `P009`) and one active installation per truck (`P007` rule 4). Restoring an archived truck or driver whose plate or phone is now taken therefore fails, and is returned as `409 ALREADY_EXISTS` (`tdrs/T003`).
- **Cairo days:** every timestamp is stored as `timestamptz` (UTC). The 7-day stats (`P010`) build their window and their per-day groups in Cairo time, with `(ts AT TIME ZONE 'Africa/Cairo')::date`, never with the server's or the laptop's time zone.
- **Edit conflicts:** every table that admins edit has an integer `version` column, raised by one on each save, so that two admins editing the same record can't silently overwrite each other (`tdrs/T003`).
- **Archiving and the activity log:** how archived rows are stored, and how the log is protected from changes, is decided in `tdrs/T009`.
- **Setup:** Both developers install native PostgreSQL `18.6` locally (`tdrs/T008`).
