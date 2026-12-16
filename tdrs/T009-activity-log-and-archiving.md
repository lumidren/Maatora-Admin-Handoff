# T009 — Activity log and archiving

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI).
## Decision

- **One activity log:** a single append-only PostgreSQL table, `activity_log`, holds every logged action from `P013`, including failed sign-ins, sign-in locks (`tdrs/T004`), live-data openings (`tdrs/T005`) and the 90-day removals below. There is no second log table.
- **Each entry:** `id`, `occurred_at` (`timestamptz`), `admin_id` (empty only for a failed sign-in with an unknown email, for removals made by the clean-up, and for the backend admin commands `create-admin`, `deactivate-admin` and `set-password`, which run outside a web session; these record the command and the target admin in `details`), `action` (for example `auth.signed_in`, `auth.sign_in_failed`, `truck.updated`, `device.installed`, `shipment.cancelled`, `live_data.opened`, `truck.removed_for_good`), `record_type` and `record_id`, `company_id` when the record belongs to a company, and `details` (`jsonb`: the old and new value of each changed field on an edit, `P013` rule 5; the email typed on a failed sign-in; the reason on a cancellation).
- **Hash chain (`P013` rule 8):** each entry stores `prev_hash` and `hash`, the SHA-256 of the entry's fields plus `prev_hash`. A backend command (`tdrs/T008`) walks the chain and reports the first entry that doesn't match, or a gap.
- **Written with the change:** the Service writes the log entry inside the same transaction as the change it records, so a change can't be saved without its entry, and a rolled-back change leaves no entry. Failed sign-ins are written in their own transaction.
- **Can't be changed, enforced by the database:** the API connects as the `maatora_app` role, which has only `INSERT` and `SELECT` on `activity_log` and can't change or disable its triggers. A trigger also refuses any `UPDATE`, `DELETE` or `TRUNCATE` on it. Only the owner role, used by Alembic through `MIGRATION_DATABASE_URL`, can change the table or its triggers; the API never reads that URL.
- **Reading the log (`P013` rule 7):** `GET /api/v1/activity-log` (`tdrs/T003`), newest first, 25 per page, filtered by admin, action, company and dates. Each company's 7-day Activity tab (`P010`) reads stats, not this log.
- **Archiving:** every table whose records can be deleted from the dashboard has `archived_at` and `archived_by`. Delete sets them; Restore clears them. Lists hide archived rows unless `?show_archived=true` (`tdrs/T003`), and the partial unique indexes ignore them (`tdrs/T002`).
- **What is kept, and the 90-day removal (`P001` rule 5):** shipments, installations, log entries and devices are never removed. An archived truck or driver that was never on a shipment and never had a device is removed for good 90 days after it was archived; anything else stays archived for good. Companies can't be deleted at all (`P003`). Log entries are kept at least a year, and nothing is removed from the log in this release (`P013` rule 6).
- **The clean-up job:** the 90-day removal runs when the API starts and then once a day, on a background thread started in FastAPI's lifespan, holding a PostgreSQL advisory lock so two runs can never overlap. Each removal writes a `…removed_for_good` log entry. It can also be run by hand with the backend command in `tdrs/T008`.

## Why

- **One table *(vs a log per feature)*:** one place to read, one set of protections and one format. The first draft had a separate `live_view_logs` table, which would have needed its own protections and its own page.
- **Same transaction *(vs logging after the commit, or in the background)*:** logging after the commit can lose entries when the process stops between the two; a background queue adds a moving part this local demo doesn't need.
- **Database role + trigger *(vs only "the app never calls UPDATE")*:** `P013` says nobody can change or delete an entry. A rule kept only in the code is broken by the first wrong query; the role stops the app, and the trigger stops anyone using a tool such as `psql` without first disabling it, which only the owner role can do.
- **Hash chain on top:** the owner role can still disable the trigger, because migrations need that power. The chain is what makes such a change visible afterwards.
- **Archive columns *(vs moving rows to archive tables)*:** archived trucks, drivers and devices must keep showing on past shipments (`P005`, `P006`, `P007`), which works with no extra joins when the row simply stays where it is.
- **A thread in the API *(vs cron or Windows Task Scheduler)*:** the dashboard runs on one local machine (`P001`), so the job needs nothing to be installed or set up per operating system, and it runs whenever the API is up.

## Consequences

- **Setup:** the two database roles are created during setup, and the trigger by an Alembic migration (`tdrs/T008`).
- **Resetting the test database:** between tests, the owner role disables the log trigger, empties every table including `activity_log`, and turns the trigger back on, all inside one transaction. This is only done in `maatora_test`; the test that checks the protection runs as `maatora_app`, with the trigger on.
- **Tests:** connected as `maatora_app`, `UPDATE`, `DELETE` and `TRUNCATE` on `activity_log` all fail; a rolled-back change leaves no entry; changing an old entry as the owner makes the chain check fail; the clean-up removes an unused truck archived 91 days ago and keeps one with a past shipment.
- **Hash chain cost:** entries must be written one at a time, so each insert takes a PostgreSQL advisory lock while it reads the previous hash. That is a single-writer point, which is fine for internal admin traffic.
- **Size:** the log only grows. For a local demo with a few admins this is small; removing entries older than a year can be added later without changing the table.
