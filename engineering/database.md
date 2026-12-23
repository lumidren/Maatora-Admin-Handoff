# Database

**Status: Accepted** (19 Dec 2026, Omar — written from `prds/P001`–`P014` and `tdrs/T001`–`T009`, proven on PostgreSQL `18.6`, replacing the earlier design). Owned by **Omar**.

The team builds this schema itself; no schema comes from the owner (`Q7`: a new system). Every table, column and constraint below cites the PRD or TDR rule it comes from. Where no spec said, the team decided on 19 Dec 2026 (marked **(19 Dec)**, listed in [Decisions made for this schema](#decisions-made-for-this-schema-19-dec-2026)).

## Why PostgreSQL

PostgreSQL `18.6` with SQLAlchemy `2.1.10` and Alembic `1.20.1` (`tdrs/T002`). It lets the database itself refuse what the PRDs forbid, even when two admins save at the same moment:
- partial unique indexes: no double booking (`P008` rule 4), one device per truck (`P007` rule 4), unique active plates and phones (`P005`, `P006`)
- composite foreign keys: company isolation (`P001` rule 6, `P003` rule 9)
- `CHECK` constraints: Draft rules, temperature and text limits (`P008`)
- role grants plus a trigger: an activity log nobody can change (`P013` rule 4, `tdrs/T009`)

## Conventions

- **Keys:** `id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY`, except `stored_files.id` (UUID, also the file name, `tdrs/T003`), `revoked_tokens.jti` (UUID, `tdrs/T004`), `sign_in_attempts.email` and `live_view_visits` (composite key, `tdrs/T005`).
- **Time and money (`tdrs/T002`):** every moment is `timestamptz` (UTC); typed calendar dates (installation, contract, purchase) are `date`. Money is `numeric(12,2)` in EGP (`P004` rule 5, `P009` rule 6).
- **Edits (`tdrs/T002`, `tdrs/T003`):** every table admins edit has `version integer NOT NULL DEFAULT 1`, raised by one on each save. A stale `version` returns `409 EDIT_CONFLICT`. `updated_at` is set by the Service on each save.
- **Archiving (`tdrs/T009`):** tables whose rows can be deleted from the dashboard (trucks, drivers, devices) have `archived_at` and `archived_by`, both set or both empty.
- **Foreign keys:** `ON DELETE RESTRICT`, so history can never be cascade-wiped (`P001` rule 5). The 90-day clean-up relies on this: the database refuses to remove a truck or driver that any shipment or installation still points to.
- **Statuses** are `text` with a `CHECK` list, in snake case (`in_progress`). The UI shows them as `P008` and `P009` write them ("In Progress").
- **Constraint names are fixed** so repositories can map each violation to its `tdrs/T003` error code ([Key rules](#key-rules-and-the-error-they-return)).
- **Normalised before saving (`tdrs/T007`):** emails are lower-cased, plates normalised, and phones stored in E.164 (`+201001234567`). The `CHECK`s guard the normalised form; Pydantic and Zod give the friendly message first.

## ERD

![Maatora Admin Dashboard — Entity-Relationship Diagram (17 PostgreSQL 18.6 tables)](figures/erd.svg)

*Full vector SVG ([`figures/erd.svg`](figures/erd.svg)) showing all 17 tables, every column/type/key/nullability marker, and all 24 foreign-key relationships in Crow's Foot notation with explicit cardinality labels (`1:1`, `1:0..1`, `1:N`, `0..1:N`, `0..1:0..1`).*

### Every relationship explained

All 24 foreign keys, read from the migrated database. Every one is `ON DELETE RESTRICT`.

| From | To | Kind | Meaning |
| --- | --- | --- | --- |
| `contracts.company_id` | `companies` | many to one | A company can sign several contracts over time (`P004`) |
| `contracts.pdf_file_id` | `stored_files` | one to one | Every contract has its own signed PDF |
| `trucks.company_id` | `companies` | many to one | A truck belongs to one company and never moves (`P005` rule 2) |
| `trucks.archived_by` | `admin_users` | many to optional one | Who deleted (archived) the truck |
| `drivers.company_id` | `companies` | many to one | A driver record belongs to one company |
| `drivers.archived_by` | `admin_users` | many to optional one | Who deleted (archived) the driver |
| `purchases.receipt_file_id` | `stored_files` | optional one to one | A purchase can have a receipt PDF (`P009` rule 6) |
| `devices.purchase_id` | `purchases` | many to one | The purchase each device came from |
| `devices.archived_by` | `admin_users` | many to optional one | Who archived the device |
| `device_installations.device_id` | `devices` | many to one | A device's installation history; only one can be active |
| `device_installations (company_id, truck_id)` | `trucks` | many to one | The truck it was fitted in, which must be the same company's |
| `subscriptions (company_id, installation_id)` | `device_installations` | one to one | Each installation has one monthly subscription (`P004` rule 3) |
| `alerts (company_id, installation_id)` | `device_installations` | zero or one to one | An installation that ended in a fault has one alert (`P014`) |
| `alerts.acknowledged_by` | `admin_users` | many to optional one | Who acknowledged the alert |
| `shipments.company_id` | `companies` | many to optional one | Empty only while a shipment has no company yet (`P008` rule 2) |
| `shipments (company_id, truck_id)` | `trucks` | many to optional one | The truck, which must be the shipment company's |
| `shipments (company_id, driver_id)` | `drivers` | many to optional one | The driver, who must be the shipment company's |
| `shipments.cancelled_by` | `admin_users` | many to optional one | Who cancelled the shipment (`P008` rule 6) |
| `telemetry_readings.device_id` | `devices` | many to one | The readings each device sent |
| `live_view_visits.shipment_id` | `shipments` | many to one | Which shipment's live data was opened |
| `live_view_visits.admin_id` | `admin_users` | many to one | Who opened it |
| `stored_files.uploaded_by` | `admin_users` | many to one | Who uploaded the PDF |
| `activity_log.admin_id` | `admin_users` | many to optional one | Who did the action; empty for clean-up, CLI commands and sign-ins with an unknown email |
| `activity_log.company_id` | `companies` | many to optional one | The company the action was about, if any |

`revoked_tokens` and `sign_in_attempts` link to nothing: the first holds signed-out session ids, the second counts wrong sign-ins for any typed email, even one with no account.

## Changes to the reference schema

The deck's reference model (slide 14) was the starting point: 11 tables. Ours has 17.

| Reference model | Ours | Reason |
| --- | --- | --- |
| `payments`, and `amount due` on `subscriptions` | No `payments` table; `subscriptions.monthly_amount` stays empty | The owner will decide later how payments work (`P004` rule 6) |
| `subscriptions` per company | One per installation | The owner's answer: per device, per month (`Q5`, `P004` rule 3) |
| `hardware_purchases` | `purchases`, with `model`, `received_by`, `supplier` and `total_cost` | Shorter name, and the purchase history must show who received the devices (`P009` rule 6) |
| `devices.purchase` optional | Required | Every device in stock can be traced to its purchase (`P009`) |
| `device_installations`: device, truck, installer, dates | Also `company_id`, who removed it and `end_reason` | Keeps the truck inside its company, and records who took the device out (`P007` rule 7) |
| `contracts.pdf` | `pdf_file_id` pointing to `stored_files` | One place for file name, type, size and who uploaded it, shared with receipts (`tdrs/T003`) |
| (none) | `alerts` | Device faults per company (`P014`) |
| (none) | `telemetry_readings`, `live_view_visits` | Live data, and logging who opened it (`P011`, `tdrs/T005`) |
| (none) | `activity_log` | Every change is logged and can't be edited (`P013`, `tdrs/T009`) |
| (none) | `revoked_tokens`, `sign_in_attempts` | Real sign-out, and a lock after 5 wrong passwords (`P002`, `tdrs/T004`) |

The gaps the deck listed as known:

| Known gap | How it's closed |
| --- | --- |
| `updated_at` | On every table admins edit, with a `version` number that refuses a stale save |
| Status enums | `text` with a `CHECK` list, so adding a status is a small migration |
| Who terminated a shipment | `cancelled_by`, `cancelled_at` and `cancel_reason` on `shipments` (`P008` rule 6) |
| Multi-product purchases | One model per purchase; two models are two purchases (`P009` rule 6) |
| Draft rule (`Q1`) | A Draft may have no company, but then no truck or driver; a `CHECK` enforces it (`P008` rule 2) |

## Tables, in migration order

Each task adds its own Alembic migration on top of the empty `0001_baseline` (`tasks/T001`), in the order of the task dependencies. `tasks/T005`, `tasks/T006` and `tasks/T011` don't depend on each other: whoever merges second sets their migration's `down_revision` to the current head. Every migration also runs the grants shown with its tables.

### `tasks/T002`: activity log

```sql
CREATE TABLE activity_log (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  occurred_at timestamptz NOT NULL,                 -- set by the Service before hashing (tdrs/T009)
  admin_id    bigint NULL,                          -- FK added in T003
  action      text   NOT NULL CHECK (action <> ''), -- e.g. auth.signed_in, truck.updated (tdrs/T009)
  record_type text   NOT NULL CHECK (record_type <> ''),
  record_id   text   NOT NULL CHECK (record_id <> ''), -- text: also holds UUIDs and typed emails
  company_id  bigint NULL,                          -- FK added in T004
  details     jsonb  NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details) = 'object'),
  prev_hash   char(64) NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{64}$'),
  hash        char(64) NOT NULL CHECK (hash ~ '^[0-9a-f]{64}$'),
  CONSTRAINT activity_log_prev_hash_key UNIQUE (prev_hash)  -- the chain can never fork
);
CREATE INDEX activity_log_occurred_at_idx ON activity_log (occurred_at DESC, id DESC);
CREATE INDEX activity_log_admin_idx       ON activity_log (admin_id, occurred_at DESC);
CREATE INDEX activity_log_company_idx     ON activity_log (company_id, occurred_at DESC);
CREATE INDEX activity_log_action_idx      ON activity_log (action, occurred_at DESC);

CREATE FUNCTION activity_log_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'activity_log is append-only: % refused', TG_OP;
END $$;
CREATE TRIGGER activity_log_immutable
  BEFORE UPDATE OR DELETE OR TRUNCATE ON activity_log
  FOR EACH STATEMENT EXECUTE FUNCTION activity_log_refuse_change();

GRANT SELECT, INSERT ON activity_log TO maatora_app;
```

- **Why (`P013`, `tdrs/T009`):** one append-only table for every logged action, with exactly the columns `tdrs/T009` lists. `admin_id` is empty only for failed sign-ins with an unknown email, clean-up removals and backend admin commands. `details` holds the old and new value of each changed field (`P013` rule 5), the typed email on a failed sign-in, or the cancel reason.
- **Can't be changed:** `maatora_app` gets `INSERT` and `SELECT` only. The statement-level trigger refuses `UPDATE`, `DELETE` and `TRUNCATE` (PostgreSQL only allows `TRUNCATE` triggers per statement). Only the owner role can disable it, which `tests/conftest.py` already does inside one transaction when it resets `maatora_test` (`ALTER TABLE activity_log DISABLE TRIGGER USER`).
- **Hash chain (`P013` rule 8):** the Service takes an advisory lock, reads the newest `hash` (or 64 zeros for the first entry), and writes `prev_hash` and `hash`. `UNIQUE (prev_hash)` is a backstop: if two writers ever skipped the lock, the second insert fails instead of forking the chain.
- **Indexes:** newest first plus the four filters of the Activity log page (`P013` rule 7).

### `tasks/T003`: admins and sign-in

```sql
CREATE TABLE admin_users (
  id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  full_name           text NOT NULL CHECK (char_length(full_name) BETWEEN 1 AND 100),
  email               text NOT NULL CHECK (email = lower(email) AND char_length(email) BETWEEN 3 AND 254),
  password_hash       text NOT NULL CHECK (password_hash <> ''), -- Argon2id (tdrs/T004)
  is_active           boolean NOT NULL DEFAULT true,
  password_changed_at timestamptz NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT admin_users_email_key UNIQUE (email)
);

CREATE TABLE sign_in_attempts (
  email        text PRIMARY KEY CHECK (email = lower(email) AND email <> ''),
  failed_count integer NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
  locked_until timestamptz NULL,
  updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE revoked_tokens (
  jti        uuid PRIMARY KEY,
  expires_at timestamptz NOT NULL                   -- auth_time + 12 h (tdrs/T004)
);
CREATE INDEX revoked_tokens_expires_at_idx ON revoked_tokens (expires_at);

ALTER TABLE activity_log ADD CONSTRAINT activity_log_admin_fk
  FOREIGN KEY (admin_id) REFERENCES admin_users (id) ON DELETE RESTRICT;

GRANT SELECT, INSERT, UPDATE         ON admin_users      TO maatora_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON sign_in_attempts TO maatora_app;
GRANT SELECT, INSERT, DELETE         ON revoked_tokens   TO maatora_app;
```

- **`admin_users` (`P001` rule 1, `P002` rules 2, 4, 9, 10, `tdrs/T004`):** one Admin role. Full name required. Email stored lower-case and unique. Deactivation is `is_active = false`, and `password_changed_at` cuts off older sessions. Admins are never deleted (no `DELETE` grant). There is no `version`, because no admin screen edits them; the backend command does (`tdrs/T008`).
- **`sign_in_attempts` (`P002` rule 8, `tdrs/T004`):** one row per typed email, unknown emails included, updated under `SELECT ... FOR UPDATE`. A success resets `failed_count`; stale unlocked rows can be pruned by the clean-up job (`DELETE` grant).
- **`revoked_tokens` (`P002` rule 5, `tdrs/T004`):** signed-out `jti`s. Expired rows are deleted on login and logout.

### `tasks/T004`: companies, contracts and stored files

```sql
CREATE TABLE companies (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name               text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
  contract_signed_on date NOT NULL,
  contract_starts_on date NOT NULL,
  contact_name       text NOT NULL CHECK (char_length(contact_name) BETWEEN 1 AND 100),
  contact_phone      text NOT NULL CHECK (contact_phone ~ '^\+[1-9][0-9]{1,14}$'),
  contact_email      text NOT NULL CHECK (char_length(contact_email) BETWEEN 3 AND 254),
  contact_address    text NOT NULL CHECK (char_length(contact_address) BETWEEN 1 AND 500),
  is_active          boolean NOT NULL DEFAULT true,
  version            integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX companies_name_key ON companies (lower(name));
CREATE INDEX companies_list_idx ON companies (is_active DESC, lower(name));

CREATE TABLE stored_files (
  id            uuid PRIMARY KEY,                   -- also the file name in UPLOAD_DIR
  original_name text NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 255),
  content_type  text NOT NULL CHECK (content_type = 'application/pdf'),
  size_bytes    integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
  uploaded_by   bigint NOT NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  uploaded_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE contracts (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id      bigint NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
  number          text NOT NULL CHECK (char_length(number) BETWEEN 1 AND 100),
  contractor_name text NOT NULL CHECK (char_length(contractor_name) BETWEEN 1 AND 100),
  signed_on       date NOT NULL,
  starts_on       date NOT NULL,
  ends_on         date NULL,
  pdf_file_id     uuid NOT NULL REFERENCES stored_files (id) ON DELETE RESTRICT,
  version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT contracts_dates_in_order CHECK (ends_on IS NULL OR ends_on >= starts_on),
  CONSTRAINT contracts_number_key UNIQUE (company_id, number),
  CONSTRAINT contracts_pdf_file_key UNIQUE (pdf_file_id)
);
CREATE INDEX contracts_company_idx ON contracts (company_id, signed_on DESC, id DESC);

ALTER TABLE activity_log ADD CONSTRAINT activity_log_company_fk
  FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE RESTRICT;

GRANT SELECT, INSERT, UPDATE ON companies    TO maatora_app;
GRANT SELECT, INSERT         ON stored_files TO maatora_app;
GRANT SELECT, INSERT, UPDATE ON contracts    TO maatora_app;
```

- **`companies` (`P003`, `P004` rules 1 and 4):**
  - Both contract dates and every contact field are required. The phone uses E.164 like drivers **(19 Dec, Q10)**, and the name is unique ignoring case **(19 Dec, Q4)**.
  - Active/Inactive is set by hand. There is no archive column and no `DELETE` grant: companies are never deleted (`P003` rule 7).
  - The list index matches "Active first, then A to Z" (`P003` rule 5).
- **`stored_files` (`tdrs/T003`, `tdrs/T007`):** metadata of PDFs saved under their UUID in `UPLOAD_DIR`, 10 MB at most (`P004` rule 2, `P009` rule 6). Rows are never updated or deleted; a replaced PDF keeps its old row as history.
- **`contracts` (`P004` rule 2):**
  - A company can have many contracts, newest (by signed date) first. Each has a number, the contractor (the customer's signatory, as a name), signed and start dates, an optional end date **(19 Dec, Q1)**, and its required PDF.
  - The number is unique within its company, and contracts are never deleted **(19 Dec, Q2)**.
  - A company can exist with no contract (`P003` rule 6).
- **Subscriptions** are read by `tasks/T004` as an empty read-only list until `tasks/T007` creates the table.

### `tasks/T005`: trucks

```sql
CREATE TABLE trucks (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id  bigint NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
  plate       text NOT NULL,
  model       text NULL CHECK (char_length(model) BETWEEN 1 AND 100),
  note        text NULL CHECK (char_length(note) <= 500),
  archived_at timestamptz NULL,
  archived_by bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  version     integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT trucks_plate_normalised CHECK (plate ~ '^[ء-ي]{1,3}[0-9]{1,4}$' AND plate !~ '[آأإةي]'),
  CONSTRAINT trucks_archived_pair CHECK ((archived_at IS NULL) = (archived_by IS NULL)),
  CONSTRAINT trucks_company_id_id_key UNIQUE (company_id, id)
);
CREATE UNIQUE INDEX trucks_plate_active_key ON trucks (plate) WHERE archived_at IS NULL;
CREATE INDEX trucks_company_idx ON trucks (company_id, archived_at);

GRANT SELECT, INSERT, UPDATE, DELETE ON trucks TO maatora_app;
```

- **Plate (`P005` rule 1, `tdrs/T007`):** only the normalised plate is saved: spaces removed, Arabic-Indic digits turned into `0`–`9`, `أ إ آ` → `ا`, `ي` → `ى`, `ة` → `ه`. The `CHECK` uses the same pattern as `tdrs/T007` (1 to 3 Arabic letters, then 1 to 4 digits) and refuses the letter forms that normalising removes, so an un-normalised plate can't get in. It is unique among active trucks in every company, so a Restore onto a taken plate fails (`P005` rule 7, `tdrs/T002`).
- **Company:** `company_id` never changes (`P005` rule 2). `UNIQUE (company_id, id)` lets shipments and installations prove a truck belongs to their company.
- **Lengths:** model 1–100 and note up to 500 characters, both optional **(19 Dec, Q3)**.
- **`DELETE`** is granted only for the 90-day clean-up (`P001` rule 5, `tdrs/T009`). The foreign keys from `shipments` and `device_installations` make the database refuse to remove a truck with history.

### `tasks/T011`: drivers

```sql
CREATE TABLE drivers (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id  bigint NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
  full_name   text NOT NULL CHECK (char_length(full_name) BETWEEN 2 AND 60),
  phone       text NOT NULL CHECK (phone ~ '^\+[1-9][0-9]{1,14}$'),
  archived_at timestamptz NULL,
  archived_by bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  version     integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT drivers_archived_pair CHECK ((archived_at IS NULL) = (archived_by IS NULL)),
  CONSTRAINT drivers_company_id_id_key UNIQUE (company_id, id)
);
CREATE UNIQUE INDEX drivers_phone_active_key ON drivers (company_id, phone) WHERE archived_at IS NULL;
CREATE INDEX drivers_company_name_idx ON drivers (company_id, lower(full_name));

GRANT SELECT, INSERT, UPDATE, DELETE ON drivers TO maatora_app;
```

- **Why (`P006` rules 1, 2, 5, 6, 7):** a full name of 2–60 characters and an E.164 phone (Egypt assumed when no country code is typed). The phone is unique among a company's active drivers, so the same person can still drive for two companies. A Restore onto a taken phone fails. The list is sorted by name, A to Z. Archiving, the 90-day removal and the `DELETE` grant work as for trucks (`P006` rule 4).

### `tasks/T006`: purchases and devices

```sql
CREATE TABLE purchases (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  purchased_on    date NOT NULL,
  model           text NOT NULL CHECK (char_length(model) BETWEEN 1 AND 100),
  quantity        integer NOT NULL CHECK (quantity >= 1),
  bought_by       text NOT NULL CHECK (char_length(bought_by) BETWEEN 1 AND 100),
  received_by     text NOT NULL CHECK (char_length(received_by) BETWEEN 1 AND 100),
  supplier        text NULL CHECK (char_length(supplier) BETWEEN 1 AND 100),
  total_cost      numeric(12,2) NULL CHECK (total_cost >= 0),
  currency        text NOT NULL DEFAULT 'EGP' CHECK (currency = 'EGP'),
  receipt_file_id uuid NULL REFERENCES stored_files (id) ON DELETE RESTRICT,
  version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT purchases_receipt_file_key UNIQUE (receipt_file_id)
);
CREATE INDEX purchases_list_idx ON purchases (purchased_on DESC, id DESC);

CREATE TABLE devices (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code          text NOT NULL CHECK (char_length(code) BETWEEN 1 AND 100),          -- the Device ID
  serial_number text NOT NULL CHECK (char_length(serial_number) BETWEEN 1 AND 100),
  purchase_id   bigint NOT NULL REFERENCES purchases (id) ON DELETE RESTRICT,
  status        text NOT NULL DEFAULT 'in_stock'
                CHECK (status IN ('in_stock', 'installed', 'fault', 'archived')),
  fault_on      date NULL,
  fault_note    text NULL CHECK (char_length(fault_note) BETWEEN 1 AND 500),
  archived_at   timestamptz NULL,
  archived_by   bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  version       integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT devices_code_key UNIQUE (code),
  CONSTRAINT devices_serial_number_key UNIQUE (serial_number),
  CONSTRAINT devices_fault_fields CHECK ((status = 'fault') = (fault_on IS NOT NULL)
                                     AND (fault_on IS NULL) = (fault_note IS NULL)),
  CONSTRAINT devices_archived_fields CHECK ((status = 'archived') = (archived_at IS NOT NULL)
                                        AND (archived_at IS NULL) = (archived_by IS NULL))
);
CREATE INDEX devices_status_idx   ON devices (status, code);
CREATE INDEX devices_purchase_idx ON devices (purchase_id);

GRANT SELECT, INSERT, UPDATE ON purchases, devices TO maatora_app;
```

- **`purchases` (`P009` rules 6 and 7):**
  - One model per purchase, with a date (not in the future, checked in the Service), a quantity of at least 1, and who bought and who received it, as typed names.
  - The supplier, the cost in EGP and the receipt PDF are optional. Purchases are never deleted **(19 Dec, Q11)**.
  - The Service locks the purchase row (`SELECT ... FOR UPDATE`) so registered devices never exceed `quantity` and `quantity` never drops below them (`tdrs/T002`).
- **`devices` (`P007`, `P009` rules 1–4):**
  - The Device ID and serial are unique forever, archived devices included (plain `UNIQUE`, not partial).
  - The model is **not stored on the device**: it comes from its purchase, so the two can never disagree (`P009` rule 6, one model per purchase).
  - `fault_on` and `fault_note` exist only while the device is Fault, and are cleared by Mark repaired or Archive **(19 Dec, Q7)** (any company alert keeps its own copy).
  - `archived_at` is set exactly when the status is Archived, and Restore always returns the device to In stock **(19 Dec, Q8)**.
  - There is no `DELETE` grant: devices are never removed (`P001` rule 5).

### `tasks/T007`: installations, subscriptions and alerts

```sql
CREATE TABLE device_installations (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id       bigint NOT NULL,
  truck_id         bigint NOT NULL,
  device_id        bigint NOT NULL REFERENCES devices (id) ON DELETE RESTRICT,
  installer_name   text NOT NULL CHECK (char_length(installer_name) BETWEEN 1 AND 100),
  installer_phone  text NOT NULL CHECK (installer_phone ~ '^\+[1-9][0-9]{1,14}$'),
  installed_on     date NOT NULL,
  end_reason       text NULL CHECK (end_reason IN ('removed', 'fault')),
  removed_on       date NULL,
  removed_by_name  text NULL CHECK (char_length(removed_by_name) BETWEEN 1 AND 100),
  removed_by_phone text NULL CHECK (removed_by_phone ~ '^\+[1-9][0-9]{1,14}$'),
  removed_at       timestamptz NULL,                 -- when the removal or fault was saved
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT device_installations_truck_same_company
    FOREIGN KEY (company_id, truck_id) REFERENCES trucks (company_id, id) ON DELETE RESTRICT,
  CONSTRAINT device_installations_end_fields CHECK (
       (end_reason IS NULL AND removed_on IS NULL AND removed_by_name IS NULL
          AND removed_by_phone IS NULL AND removed_at IS NULL)
    OR (end_reason IS NOT NULL AND removed_on IS NOT NULL AND removed_by_name IS NOT NULL
          AND removed_by_phone IS NOT NULL AND removed_at IS NOT NULL)),
  CONSTRAINT device_installations_dates_in_order CHECK (removed_on IS NULL OR removed_on >= installed_on),
  CONSTRAINT device_installations_company_id_id_key UNIQUE (company_id, id)
);
CREATE UNIQUE INDEX device_installations_one_per_device ON device_installations (device_id) WHERE removed_on IS NULL;
CREATE UNIQUE INDEX device_installations_one_per_truck  ON device_installations (truck_id)  WHERE removed_on IS NULL;
CREATE INDEX device_installations_truck_idx  ON device_installations (truck_id, installed_on DESC);
CREATE INDEX device_installations_device_idx ON device_installations (device_id, installed_on DESC);

CREATE TABLE subscriptions (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id      bigint NOT NULL,
  installation_id bigint NOT NULL,
  starts_on       date NOT NULL,
  ends_on         date NULL,
  monthly_amount  numeric(12,2) NULL CHECK (monthly_amount >= 0),
  currency        text NOT NULL DEFAULT 'EGP' CHECK (currency = 'EGP'),
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT subscriptions_installation_same_company
    FOREIGN KEY (company_id, installation_id) REFERENCES device_installations (company_id, id) ON DELETE RESTRICT,
  CONSTRAINT subscriptions_installation_key UNIQUE (installation_id),
  CONSTRAINT subscriptions_dates_in_order CHECK (ends_on IS NULL OR ends_on >= starts_on)
);
CREATE INDEX subscriptions_company_idx ON subscriptions (company_id, starts_on DESC, id DESC);

CREATE TABLE alerts (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id      bigint NOT NULL,
  installation_id bigint NOT NULL,
  fault_on        date NOT NULL,
  fault_note      text NOT NULL CHECK (char_length(fault_note) BETWEEN 1 AND 500),
  acknowledged_by bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  acknowledged_at timestamptz NULL,
  resolved_at     timestamptz NULL,                 -- NULL = open
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT alerts_installation_same_company
    FOREIGN KEY (company_id, installation_id) REFERENCES device_installations (company_id, id) ON DELETE RESTRICT,
  CONSTRAINT alerts_installation_key UNIQUE (installation_id),
  CONSTRAINT alerts_acknowledged_pair CHECK ((acknowledged_by IS NULL) = (acknowledged_at IS NULL))
);
CREATE INDEX alerts_company_idx ON alerts (company_id, resolved_at, fault_on DESC, id DESC);

GRANT SELECT, INSERT, UPDATE ON device_installations, subscriptions, alerts TO maatora_app;
```

- **`device_installations` (`P007` rules 3–6, `P009` rule 3):**
  - Each row records the installer's name and E.164 phone and the typed install date.
  - **Remove from truck** (`end_reason = 'removed'`) and **Report fault** or marking an installed device Fault in stock (`'fault'`) both record a typed removal/fault date (`removed_on`) and who took the device out (`removed_by_name`, `removed_by_phone`) **(19 Dec, Q5 and Q6)**.
  - The two partial unique indexes (`WHERE removed_on IS NULL`, matching `tdrs/T002`) give one active installation per device and per truck (`P007` rule 4).
  - The composite FK proves the truck belongs to `company_id`, which never changes because trucks never move (`P005` rule 2). That gives company isolation in the database (`P001` rule 6).
  - `created_at` is the boundary `tdrs/T005` uses for live readings. `removed_at` is its matching end, so the 7-day stats count a moved device's readings only for the company that had it (`P010` rule 1).
  - Rows are never deleted (`P001` rule 5).
- **`subscriptions` (`P004` rules 3, 5, 6):**
  - Exactly one per installation (`UNIQUE (installation_id)`). It is created when the device is installed and ended (`ends_on = removed_on`) in the same transaction as the removal or fault, so the subscriptions always match the installed devices.
  - `monthly_amount` stays empty and the table read-only in the API until the owner decides on payments.
- **`alerts` (`P014`):**
  - At most one per installation, created only by a fault that ends an installation (`P014` rule 1); a device that goes Fault in stock has no alert.
  - It keeps its own copy of the fault date and note, so they survive Mark repaired or Archive **(19 Dec, Q7)**. The Device ID and plate come through the installation.
  - Acknowledge sets who and when (`P014` rule 4). Resolved means `resolved_at` is set, on repair or archive (`P014` rule 6). Alerts are never deleted.

### `tasks/T012`: shipments

```sql
CREATE SEQUENCE shipment_code_seq START WITH 101;

CREATE TABLE shipments (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code          text NOT NULL DEFAULT ('S-' || nextval('shipment_code_seq')),
  status        text NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'planned', 'in_progress', 'completed', 'cancelled')),
  company_id    bigint NULL REFERENCES companies (id) ON DELETE RESTRICT,
  truck_id      bigint NULL,
  driver_id     bigint NULL,
  origin        text NULL CHECK (char_length(origin) BETWEEN 2 AND 100),
  destination   text NULL CHECK (char_length(destination) BETWEEN 2 AND 100),
  temp_min_c    numeric NULL CHECK (temp_min_c BETWEEN -40 AND 40 AND temp_min_c = round(temp_min_c, 1)),
  temp_max_c    numeric NULL CHECK (temp_max_c BETWEEN -40 AND 40 AND temp_max_c = round(temp_max_c, 1)),
  planned_start timestamptz NULL,
  planned_end   timestamptz NULL,
  actual_start  timestamptz NULL,
  actual_end    timestamptz NULL,
  cancel_reason text NULL CHECK (char_length(cancel_reason) BETWEEN 2 AND 200),
  cancelled_by  bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  cancelled_at  timestamptz NULL,
  version       integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT shipments_code_key UNIQUE (code),
  CONSTRAINT shipments_truck_same_company
    FOREIGN KEY (company_id, truck_id) REFERENCES trucks (company_id, id) ON DELETE RESTRICT,
  CONSTRAINT shipments_driver_same_company
    FOREIGN KEY (company_id, driver_id) REFERENCES drivers (company_id, id) ON DELETE RESTRICT,
  CONSTRAINT shipments_no_company_no_resources
    CHECK (company_id IS NOT NULL OR (truck_id IS NULL AND driver_id IS NULL)),
  CONSTRAINT shipments_planned_fields_required CHECK (status IN ('draft', 'cancelled') OR (
    company_id IS NOT NULL AND truck_id IS NOT NULL AND driver_id IS NOT NULL
    AND origin IS NOT NULL AND destination IS NOT NULL
    AND temp_min_c IS NOT NULL AND temp_max_c IS NOT NULL
    AND planned_start IS NOT NULL AND planned_end IS NOT NULL)),
  CONSTRAINT shipments_limits_in_order CHECK (temp_min_c <= temp_max_c),
  CONSTRAINT shipments_planned_times_in_order CHECK (planned_end > planned_start),
  CONSTRAINT shipments_actual_times_in_order CHECK (actual_end >= actual_start),
  CONSTRAINT shipments_unstarted_has_no_actual_start
    CHECK (status NOT IN ('draft', 'planned') OR actual_start IS NULL),
  CONSTRAINT shipments_started_has_actual_start
    CHECK (status NOT IN ('in_progress', 'completed') OR actual_start IS NOT NULL),
  CONSTRAINT shipments_completed_actual_end CHECK ((status = 'completed') = (actual_end IS NOT NULL)),
  CONSTRAINT shipments_cancel_fields CHECK (
    (status = 'cancelled') = (cancel_reason IS NOT NULL)
    AND (cancel_reason IS NULL) = (cancelled_by IS NULL)
    AND (cancel_reason IS NULL) = (cancelled_at IS NULL))
);
ALTER SEQUENCE shipment_code_seq OWNED BY shipments.code;
CREATE UNIQUE INDEX shipments_one_open_per_truck  ON shipments (truck_id)  WHERE status IN ('planned', 'in_progress');
CREATE UNIQUE INDEX shipments_one_open_per_driver ON shipments (driver_id) WHERE status IN ('planned', 'in_progress');
CREATE INDEX shipments_list_idx          ON shipments (created_at DESC, id DESC);
CREATE INDEX shipments_company_list_idx  ON shipments (company_id, created_at DESC, id DESC);
CREATE INDEX shipments_company_start_idx ON shipments (company_id, planned_start);

GRANT SELECT, INSERT, UPDATE ON shipments TO maatora_app;
GRANT USAGE, SELECT ON SEQUENCE shipment_code_seq TO maatora_app;
```

- **Why (`P008`):**
  - Five statuses and codes S-101, S-102, … from a sequence owned by `shipments.code`, never reused (rules 1 and 12). Owning the sequence ensures `TRUNCATE TABLE shipments RESTART IDENTITY` in `tests/conftest.py` resets test codes cleanly back to `S-101`. A save that rolls back skips its number, which never comes back.
  - A Draft can have no company, but then no truck or driver (rule 2). Every other status except Cancelled needs all the Planned fields (rule 3); a Draft cancelled before it was complete stays incomplete.
  - The composite FKs make the truck and driver belong to the shipment's company (rule 3, `P005` rule 3). The partial unique indexes stop double booking, even for two saves at the same moment (rule 4).
  - Temperature limits are −40 to +40 with at most one decimal. The column is plain `numeric` with a rounding `CHECK`, so `2.55` is refused rather than silently rounded (rule 12, AC). Routes are 2–100 characters and cancel reasons 2–200 (rule 12). Cancelling records who and when (rule 6). Started and completed shipments must have their real times (AC "real start and end times are recorded"), and unstarted shipments cannot carry an `actual_start` or `actual_end`.
  - Lists are newest first (rule 13). The 7-day stats use the planned start in Cairo days (`P010`, `tdrs/T002`).
  - There is no `DELETE` grant: shipments are never removed (`P001` rule 5).

### `tasks/T009`: telemetry and live views

```sql
CREATE TABLE telemetry_readings (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  device_id     bigint NOT NULL REFERENCES devices (id) ON DELETE RESTRICT,
  recorded_at   timestamptz NOT NULL,
  latitude      numeric(8,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
  longitude     numeric(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
  temperature_c numeric(5,2) NOT NULL,
  device_status text NOT NULL CHECK (char_length(device_status) BETWEEN 1 AND 100),
  warning_note  text NULL CHECK (char_length(warning_note) BETWEEN 1 AND 500),
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX telemetry_readings_device_time_idx ON telemetry_readings (device_id, recorded_at DESC);

CREATE TABLE live_view_visits (
  admin_id       bigint NOT NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
  shipment_id    bigint NOT NULL REFERENCES shipments (id) ON DELETE RESTRICT,
  session_jti    uuid NOT NULL,
  last_called_at timestamptz NOT NULL,
  PRIMARY KEY (admin_id, shipment_id, session_jti)
);
CREATE INDEX live_view_visits_jti_idx       ON live_view_visits (session_jti);
CREATE INDEX live_view_visits_last_call_idx ON live_view_visits (last_called_at);

GRANT SELECT, INSERT                 ON telemetry_readings TO maatora_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON live_view_visits   TO maatora_app;
```

- **`telemetry_readings` (`tdrs/T005`, `P011` rule 2, `P010` rule 5):** sample readings linked to the stock device: position, temperature, the device's status and an optional warning it sent. There are no door or stop counts. `device_status` is free text from the generator, shown as it is **(19 Dec, Q9)**. Readings are append-only (no `UPDATE`/`DELETE`). They are written through `maatora_app` by the seed and generator (`tdrs/T008`, `tasks/T010`).
- **`live_view_visits` (`tdrs/T005`, `P011` rule 6):** a working table, updated in place on each `/live` call to detect a new viewing. Rows are deleted on sign-out (by `session_jti`) and after 12 hours by the clean-up. It is not the log; the `live_data.opened` entry in `activity_log` is.

### `tasks/T008`, `tasks/T010`, `tasks/T013`, `tasks/T014`

No new tables. `tasks/T008` reads `activity_log`, `tasks/T013` updates `shipments`, `tasks/T014` reads `shipments`, `device_installations` and `telemetry_readings`, and `tasks/T010` writes to every table through the Services.

## Roles and grants

Two roles (`tdrs/T008`, `tdrs/T009`, `README.md`): **`maatora_owner`** owns every table, runs Alembic (`MIGRATION_DATABASE_URL`) and resets `maatora_test`. **`maatora_app`** (`NOSUPERUSER NOCREATEDB NOCREATEROLE`, `USAGE` on schema `public`) is used by the API, the CLI and the seed (`DATABASE_URL`).

| Table | `maatora_app` gets | No `DELETE` because… |
| --- | --- | --- |
| `activity_log` | SELECT, INSERT | nobody can change the log (`P013` rule 4) |
| `admin_users` | SELECT, INSERT, UPDATE | admins are deactivated, never deleted (`P002` rule 9) |
| `sign_in_attempts` | SELECT, INSERT, UPDATE, DELETE | — (stale unlocked rows pruned by clean-up, `tdrs/T004`) |
| `revoked_tokens` | SELECT, INSERT, DELETE | — (expired rows are pruned, `tdrs/T004`) |
| `companies`, `contracts` | SELECT, INSERT, UPDATE | never deleted (`P003` rule 7, Q2) |
| `stored_files` | SELECT, INSERT | file history is kept |
| `trucks`, `drivers` | SELECT, INSERT, UPDATE, DELETE | — (90-day clean-up, `tdrs/T009`) |
| `purchases`, `devices` | SELECT, INSERT, UPDATE | never removed (`P001` rule 5, Q11) |
| `device_installations`, `subscriptions`, `alerts` | SELECT, INSERT, UPDATE | history kept (`P001` rule 5, `P014` rule 6) |
| `shipments` (+ `USAGE, SELECT` on `shipment_code_seq`) | SELECT, INSERT, UPDATE | never removed (`P001` rule 5) |
| `telemetry_readings` | SELECT, INSERT | readings are append-only |
| `live_view_visits` | SELECT, INSERT, UPDATE, DELETE | — (pruned, `tdrs/T005`) |

## Key rules and the error they return

Each rule is enforced by the database, and the repository maps the named constraint to a `tdrs/T003` code. No new error code is needed.

| Rule | Enforced by | Error |
| --- | --- | --- |
| One Planned/In Progress shipment per truck and per driver (`P005` rule 3, `P008` rule 4) | `shipments_one_open_per_truck`, `shipments_one_open_per_driver` | `409 ALREADY_BOOKED` |
| Truck and driver belong to the shipment's company (`P008` rule 3) | `shipments_truck_same_company`, `shipments_driver_same_company` | `422 VALIDATION_FAILED` |
| Draft without a company has no truck or driver; Planned fields required (`P008` rules 2 and 3) | `shipments_no_company_no_resources`, `shipments_planned_fields_required` | `422 VALIDATION_FAILED` |
| One active installation per device and per truck (`P007` rule 4) | `device_installations_one_per_device`, `device_installations_one_per_truck` | `409 DEVICE_INSTALLED` |
| Installation's truck in the same company; subscription and alert in the installation's company (`P001` rule 6) | `*_same_company` FKs | `422 VALIDATION_FAILED` |
| Unique active plate / phone, including on Restore (`P005` rules 1 and 7, `P006` rules 2 and 5) | `trucks_plate_active_key`, `drivers_phone_active_key` | `409 ALREADY_EXISTS` |
| Unique Device ID and serial, forever (`P009` rule 1) | `devices_code_key`, `devices_serial_number_key` | `409 ALREADY_EXISTS` |
| Unique company name (Q4), contract number per company (Q2), admin email | `companies_name_key`, `contracts_number_key`, `admin_users_email_key` | `409 ALREADY_EXISTS` |
| Limits, lengths, date order, formats (`P006`, `P008` rule 12, `P009`) | the column `CHECK`s | `422 VALIDATION_FAILED` |
| Nobody changes the log (`P013` rule 4) | grants + `activity_log_immutable` | (refused by the DB; the API never tries) |
| Truck or driver with history is never removed (`P001` rule 5) | `ON DELETE RESTRICT` FKs | (the clean-up skips it) |

## Rules kept in the Services

These need the current date, another table's state, or a sequence of steps, so they live in the Services, inside one transaction (`tdrs/T002`, `architecture.md`):

- **Edits:** check `version`, raise it, set `updated_at` (`409 EDIT_CONFLICT`).
- **Dates not in the future:** purchase date, install, removal and fault dates. Install is not before the purchase date or the device's last `removed_on` (`P007` rule 3, `P009` rule 6).
- **Shipments:**
  - Allowed status moves (`P008` rule 5, `409 INVALID_TRANSITION`). Only an Active company can be Planned (`P003` rule 7, `P008` rule 2).
  - A Planned shipment can't start while its truck or driver is archived (`P008` rule 8). Only the truck or driver can change while In Progress (`P008` rule 11).
- **Trucks and drivers:** archiving a truck with an active installation is refused (`409 DEVICE_INSTALLED`, `P005` rule 6). Archiving a booked truck or driver needs `?confirm=true` after `409 CONFIRM_REQUIRED` (`P005` rule 4).
- **Devices:** install only an In stock device into an active truck (`P007` rule 2). Install, removal and fault keep `devices.status`, the installation, its subscription and the alert in step (`P004` rule 3, `P007`, `P009` rule 3, `P014`). An installed device can't be archived (`P009` rule 4); archiving a Fault device clears `devices.fault_on`/`fault_note` (its alert keeps its own copy and gets `resolved_at`). Restore returns an archived device to In stock (Q8).
- **Purchases:** the device count stays within the quantity, under `SELECT ... FOR UPDATE` (`P009` rule 7).
- **Logging:** every change writes its `activity_log` entry in the same transaction (`tdrs/T009`).
- **90-day clean-up:** removes trucks and drivers archived more than 90 days ago that no shipment or installation points to, and logs each removal (`P001` rule 5, `tdrs/T009`).

## Decisions made for this schema (19 Dec 2026)

No spec covered these, so Omar decided them on 19 Dec 2026 and synced them into `P003`, `P004`, `P005`, `P007`, `P009`, and `P011` (`P004`, `P005`, `P007`, `P011` flagged for lumidren):

| ID | Decision | Synced into |
| --- | --- | --- |
| Q1 | A contract has `signed_on` and `starts_on` (required) and `ends_on` (optional, not before the start) | `P004` rule 7 |
| Q2 | A contract number is unique within its company; contracts can't be deleted | `P004` rule 7 |
| Q3 | Names and short text are 1–100 characters, notes up to 500, address 1–500 | `P003`, `P004`, `P005`, `P007`, `P009` |
| Q4 | Company names are unique, ignoring capital letters | `P003` rule 11 |
| Q5 | Report fault takes a typed date (not in the future, not before installation) and a required note | `P007` rule 7 |
| Q6 | Report fault records who took the device out (name and phone), like Remove | `P007` rule 7 |
| Q7 | A device's fault date and note are kept on the device while it's Fault and cleared on Mark repaired or Archive; its alert keeps its own copy | `P009` rule 8 |
| Q8 | Restoring an archived device puts it In stock | `P009` rule 8 |
| Q9 | A reading's device status is free text from the device (sample generator), shown as it is | `P011` rule 8 |
| Q10 | A company contact phone is international, Egypt assumed, saved as `+20…` | `P004` rule 7 |
| Q11 | Purchases are never deleted | `P009` rule 8 |

## Open points

- Flag the 19 Dec rule additions in `P004`, `P005`, `P007`, and `P011` for lumidren's review.
