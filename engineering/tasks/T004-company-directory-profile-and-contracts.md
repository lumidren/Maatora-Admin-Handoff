# T004 · Company directory, 7-tab shell, profile, contracts, and subscriptions view

Status: Blocked
Depends on: tasks/T001, tasks/T002, tasks/T003
Specs: P001, P003, P004, P012, P013, tdrs/T001, tdrs/T002, tdrs/T003, tdrs/T004, tdrs/T006, tdrs/T007, tdrs/T008, tdrs/T009
Owner: lumidren
Planned: 2026-12-12

## What
Build the authenticated dashboard navigation shell (4 top-level menu items: Companies, Shipments, Device stock, Activity log), the searchable/filterable/paginated Companies directory, the 7-tab company detail view (`Profile & Contract`, `Trucks`, `Drivers`, `Devices`, `Shipments`, `Activity (7 days)`, `Alerts`), and full company profile + contract PDF management (create/edit company profile, toggle Active/Inactive with optimistic `version` locking, add/list contracts newest-first with mandatory <= 10 MB PDF upload and authenticated download, and render the read-only Subscriptions section).

## Why
`P001` lands signed-in admins on the Companies list, and `P003`/`P004` establish the company directory, strict company isolation, and 7-tab container that every company-side feature (`tasks/T005` Trucks, Drivers, Devices, Shipments, 7-day Activity, Alerts) plugs into.

## How
1. Database:
   - Waits for the owner's database schema, which hasn't been handed over yet (`engineering/database.md`). When it arrives, run `/groom-task` on this task to write this step from his schema.
2. Repository:
   - Add SQLAlchemy models in `backend/app/models/company.py` and `backend/app/models/stored_file.py`.
   - Add `backend/app/repositories/company_repository.py`:
     - List companies sorted deterministically by `is_active DESC, lower(name) ASC, id ASC` (`page_size` default 25, cap 100), searching `name`, `contact_name`/`contact_email`/`contact_phone`, or any linked contract signatory via `EXISTS (SELECT 1 FROM contracts c WHERE c.company_id = companies.id AND c.contractor_name ILIKE :q ESCAPE '\\')`, every pattern built with `escape_ilike()` from `query_utils.py` (`tasks/T001`) so `%` and `_` typed by an admin match literally (never a raw `LEFT JOIN` that duplicates company rows or inflates `total`), filtering `all` / `active` / `inactive`, and returning summary counts (`trucks_count`, `drivers_count`, `devices_count`, `active_shipments_count` — returning `0` until those tables exist in `tasks/T005`+).
     - Get by ID; create; update with optimistic `version` check (`WHERE id = :id AND version = :expected_version`, incrementing `version` and explicitly setting `updated_at = now()`); create/list contracts newest-first (`ORDER BY signed_on DESC, id DESC`, paginated `{items, total, page, page_size}`) scoped strictly to `company_id`; create/get `stored_files`. Calls `session.flush()` inside `try/except IntegrityError` only.
3. Validation schema:
   - Add `backend/app/schemas/company_schemas.py` (`extra="forbid"`, `str_strip_whitespace=True`, required `name`, `contract_signed_on`, `contract_starts_on`, `contact_name`, `contact_phone` via `phonenumbers==9.0.45` default region `EG`, `contact_email` via `email-validator==2.4.0`, `contact_address`; `PATCH` is a partial update: any subset of the profile fields plus the required `version`, so the Active/Inactive toggle sends only `{is_active, version}`; `contact_phone` is stored in canonical E.164 and `contact_email` lower-cased; `?search=` is limited to `max_length=100`; `ContractCreate` with `number`, `contractor_name`, `signed_on`, `starts_on`, optional `ends_on` checked `ends_on >= starts_on` when provided).
   - Add reusable Actions-layer PDF upload validator (`backend/app/actions/file_upload.py` per `tdrs/T007`) enforcing `Content-Length <= 10 MB` upfront, chunked streaming stop at `> 10 MB` (`413 FILE_TOO_LARGE`), and `%PDF-` magic bytes + `application/pdf` (`422 NOT_A_PDF`). Empty or under-5-byte files are `422 NOT_A_PDF`. The upload is read once: the validator either streams straight to disk or rewinds with `seek(0)` before writing, so the saved file is never 0 bytes. Unexpected multipart form fields are refused with `422`, because `Form(...)` doesn't apply `extra="forbid"` by itself. The helper also exposes the shared `uuid4()` disk writer and the path-containment check, reused by `tasks/T006` for receipts.
   - Add matching Zod schemas in `frontend/src/schemas/company.schema.ts` + shared valid/invalid email/phone/date fixture tests (`tdrs/T007`).
4. Service:
   - Add `backend/app/services/company_service.py`:
     - Create company (no contract required on create, `P003` rule 6), update company profile & `is_active` toggle (returning `409 EDIT_CONFLICT` on stale `version`; no delete method exists, `P003` rule 7).
     - Add contract with mandatory PDF: first checks the company exists (`404 NOT_FOUND`) before anything is written to disk, then streams PDF to UUID file in `UPLOAD_DIR`, creates `stored_files` + `contracts` inside one transaction, and deletes the orphaned UUID file if the DB transaction rolls back (`tdrs/T003`).
     - Stream contract PDF by `(company_id, contract_id)` verifying company ownership (`404 NOT_FOUND` across companies).
     - Write `company.created`, `company.updated` (with `{field: {old, new}}` diffs excluding unchanged fields), and `contract.created` entries to `activity_log` inside the same transaction (`P013`, `tdrs/T009`).
5. Action / controller:
   - Add `backend/app/actions/company_actions.py` (all routes protected by `require_admin`, which sets `Cache-Control: no-store` and refreshes the sliding cookie):
     - `GET /api/v1/companies` (`?search=`, `?status=all|active|inactive`, `?page=1&page_size=25` → `{items, total, page, page_size}`)
     - `POST /api/v1/companies`
     - `GET /api/v1/companies/{company_id}` (`404 NOT_FOUND` → `"Company not found"`)
     - `PATCH /api/v1/companies/{company_id}` (carries `version`)
     - `GET /api/v1/companies/{company_id}/contracts` (`?page=1&page_size=25` → `{items, total, page, page_size}`) & `POST /api/v1/companies/{company_id}/contracts` (`multipart/form-data` with required PDF)
     - `GET /api/v1/companies/{company_id}/contracts/{contract_id}/pdf` (authenticated view: `Content-Type: application/pdf`, `X-Content-Type-Options: nosniff`, `Content-Disposition: inline; filename="<sanitized>.pdf"` so PDFs open directly in browser tabs per `P004` and `tdrs/T004`, never exposing disk paths. Before serving, the resolved path must pass `.resolve().is_relative_to(upload_root)`. Extra headers, matching `tdrs/T003`: `Content-Security-Policy: default-src 'none'; object-src 'self'; script-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` (`object-src 'self'` lets Chrome's built-in viewer show the PDF), `Cross-Origin-Resource-Policy: same-origin`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`. The filename keeps only `[A-Za-z0-9._-]`, falling back to `contract.pdf`)
     - `GET /api/v1/companies/{company_id}/subscriptions` (`?page=1&page_size=25` → read-only `{items, total, page, page_size}`; empty until Devices/Installations task creates `subscriptions`; still answers `404 NOT_FOUND` for a company that doesn't exist)
   - Add `frontend/src/api/companies.api.ts` (typed client + TanStack Query hooks).
6. UI:
   - Use shadcn/ui base parts from `engineering/design-system/components.md` (`Button`, `Input`, `Label`, `Select`, `Table`, `Tabs`, `Card`, `Badge`, `Dialog`, `Skeleton`, `Toast`) (the helpers are pinned in `tdrs/T006` and `shadcn init` runs in `tasks/T001`).
   - Build the authenticated layout shell (`240 px` fixed left sidebar per `engineering/design-system/usage.md`) with the **4** top-level nav items (`Companies`, `Shipments`, `Device stock`, `Activity log` per `P001`/`P003`/`P013`/`P014`, matching `engineering/design-system/components.md` since 13 Dec 2026) + admin full name + Sign out button.
   - Build `frontend/src/pages/CompaniesPage.tsx`: table showing every `P003` rule 2 column (company name, Active/Inactive badge, contract signed date, contract start date, contact person, and counts for trucks, drivers, devices, and active shipments with `tabular-nums`), Active companies first then A–Z, 25/page pagination, search input (name/contact/contractor), `All` / `Active` / `Inactive` filter, Clear filters button, empty state `"No companies match your search"`, and Add company dialog/form (no delete button anywhere).
   - Build `frontend/src/pages/CompanyDetailPage.tsx`: `"Company not found"` on 404, company header with Active/Inactive status badge & toggle, and the 7 tabs (`Profile & Contract`, `Trucks`, `Drivers`, `Devices`, `Shipments`, `Activity (7 days)`, `Alerts` — tabs not yet implemented show clean empty placeholders).
   - Inside `Profile & Contract` tab: editable company profile form (handles `409 EDIT_CONFLICT` with reload prompt), Contracts section (newest-first list, Add contract form with required PDF <= 10 MB, open PDF link), and read-only Subscriptions section (EGP, empty state until devices are installed). Format dates as `"10 Dec 2026"` and money as `"EGP 1,250.00"` (`P012` rule 6, `usage.md`). Token-only styling (`npm run check:tokens`), keyboard navigation, and `1024 px` / `200%` zoom compliance (`P012`).

## Acceptance Criteria
- [ ] Searching Companies by company name, contact, or contract signatory filters accurately with no duplicate rows when a company has multiple contracts; Clear filters restores the full list; no matches displays `"No companies match your search"` (`P003`).
- [ ] Companies sort Active first then A–Z (case-insensitive), showing all `P003` rule 2 columns (dates, contact, and 4 counts), with 25 rows per page and a 26th company on page 2 (`P003`).
- [ ] Adding a company with both contract dates and all 4 contact fields (without a contract) persists across reload; leaving email empty is refused (`P003`, `P004`).
- [ ] There is no delete action for companies; toggling a company Inactive keeps it viewable and editable, and stale `version` edits return `409 EDIT_CONFLICT` with a reload option (`P003`, `tdrs/T003`).
- [ ] Adding two contracts displays the newest first and opens its PDF inline in a browser tab via the authenticated route; a missing PDF, a > 10 MB PDF (`413 FILE_TOO_LARGE`), and a non-PDF file (`422 NOT_A_PDF`) are all refused (`P004`, `tdrs/T003`, `tdrs/T007`).
- [ ] Opening an unknown company ID shows `"Company not found"`, and every company detail view shows all 7 tabs scoped strictly to that company (`P003`).
- [ ] Creating/editing a company or adding a contract writes entries (with old/new diffs excluding unchanged fields on edit) to `activity_log` in the same transaction (`P013`, `tdrs/T009`).
- [ ] All backend (`ruff`, `mypy`, `pytest` on `maatora_test`) and frontend (`tsc`, `eslint`, `prettier`, `vitest`, `check:tokens`) gates pass.

## Blockers
- The owner's database schema hasn't been handed over yet (`engineering/database.md`); this task's Database step is written from it once it arrives.

## Open Questions
- 2026-12-12 · Lineup & schema split for Companies (`T004`)? (Incremental migration in `T004` with read-only empty subscriptions view until Devices/Installations create `subscriptions`; Recommended: Incremental) → Incremental migration in `T004` (`Owner: lumidren`).
- 2026-12-13 · Database step removed until the owner hands over his database schema (lumidren). Re-plan it with `/groom-task` when the schema arrives.
