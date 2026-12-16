# T007 — Validation library

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Backend part written by Omar (backend), frontend part by lumidren (UI).

## Decision

- **Backend (`BE`):**
  - **Schemas & payload validation:** Pydantic `2.14.4` (`ConfigDict(extra="forbid", str_strip_whitespace=True)` on inputs, `AwareDatetime` for timestamps, `Decimal` for money)
  - **Config validation:** pydantic-settings `2.16.4`
  - **Email & phone checks:** email-validator `2.4.0` and phonenumbers `9.0.45`
  - **PDF upload validator:** Dedicated Actions-layer helper on `UploadFile` (`python-multipart 0.0.34`) enforcing `<= 10 MB` (`413`) and `%PDF-` magic bytes + `application/pdf` (`422`) per `P004`, `P009` and `tdrs/T003`
- **Frontend (`UI` — lumidren):** Backend is the single source of truth; forms check first for instant feedback.
  - **Form schemas:** Zod `4.6.7`
  - **Forms:** react-hook-form `7.92.0`, connected to Zod by @hookform/resolvers `7.0.9`
  - **Phone fields:** typed with the country code shown; a number typed without one is read as Egyptian (`+20`, `P006` rule 1); the backend's phonenumbers check, with `EG` as its default region, is the one that decides (`P006`, `P007`)

## Why

- **Pydantic `2.14.4` *(vs manual checks / Marshmallow)*:** Native to FastAPI (`tdrs/T001`), blocks unexpected fields and trims spaces at the Actions layer, updates `/openapi.json` automatically, keeps `timestamptz`/`numeric(12,2)` exact (`tdrs/T002`), and enforces cross-field PRD rules (company-less `Draft` clears truck/driver, `temp_min <= temp_max`, `planned_end > planned_start`, required cancel reason in `P008`; non-future dates and `quantity >= 1` in `P007`/`P009`; Egyptian plates in `P005`; the admin password rule in `P002` rule 11, checked by the admin command in `tdrs/T008`).
- **pydantic-settings `2.16.4` *(vs `os.getenv`)*:** Fails fast on startup if `.env` misses `DATABASE_URL`, `JWT_SECRET_KEY`, `UPLOAD_DIR`, `FRONTEND_ORIGIN` or timeout settings, or if `JWT_SECRET_KEY` is shorter than 32 bytes (`tdrs/T004`, `tdrs/T005`).
- **email-validator `2.4.0` & phonenumbers `9.0.45` *(vs custom regex)*:** RFC-accurate email normalization (`P002`, `P004`) and reliable international phone checks (`P006`, `P007`).
- **Zod `4.6.7` + react-hook-form `7.92.0` *(vs server-only validation / generating Zod from OpenAPI)*:** The admin sees a mistake under the field before pressing Save, instead of after a round trip. Generating Zod from `/openapi.json` would add another tool and loses cross-field rules such as `temp_min <= temp_max`.
- **Actions-layer PDF helper *(vs trusting MIME header alone)*:** Reads magic bytes (`%PDF-`) and byte length cleanly on `UploadFile` streams instead of relying on spoofing-prone file extensions.

## Consequences

- **Boundary split:** Input shape, format and upload checks live in the Actions layer (Pydantic + PDF helper); DB-dependent rules (unique plate/`Device ID`, double-booking, stock state transitions) live in Services and PostgreSQL constraints.
- **Error UX:** One FastAPI exception handler maps Pydantic `422` errors into our standard `{ "error": { "code", "message", "details" } }` envelope (`tdrs/T003`) so lumidren's UI highlights exact fields.
- **Frontend versions:** pinned above (Zod `4.6.7`, react-hook-form `7.92.0`, @hookform/resolvers `7.0.9`).
- **Rules written twice:** each limit from a PRD (plate format, `temp_min <= temp_max`, non-future dates, 10 MB PDF) is stated in the Pydantic model and the Zod schema in the same commit. The form is a convenience; the API is the guard, because anything in the browser can be changed by whoever controls it. To stop the two from drifting apart, one shared list of valid and invalid example inputs (plates, phones, dates, temperatures) is run by both the pytest and the Vitest tests.
- **Plate normalising (`P005`):** before a plate is checked, compared or saved, the same function on both sides removes spaces, turns Arabic-Indic digits (`٠`–`٩`) into `0`–`9`, and turns letter variants into one form (`أ`, `إ` and `آ` into `ا`; `ي` into `ى`; `ة` into `ه`). The normalised plate must then be 1 to 3 Arabic letters followed by 1 to 4 digits (`P005` rule 1). Only the normalised plate is saved, so `ط ٣٤٥` and `ط345` are the same plate, and the unique index (`tdrs/T002`) can't be dodged by typing it differently.
- **Error mapping:** the UI reads `error.details` from the `422` envelope and shows each message under the field with the same name.
- **Frontend in code (added 15 Dec 2026 by lumidren, an example of the decision, no decision changed):**

  ```ts
  // The same plate rule as the Pydantic model (P005 rule 1): normalise first, then check
  const truckSchema = z.object({
    plate: z.string().transform(normalisePlate).pipe(z.string().regex(/^[ء-ي]{1,3}\d{1,4}$/)),
  });

  // react-hook-form shows the mistake under the field before Save is pressed
  const form = useForm({ resolver: zodResolver(truckSchema) });

  // The API still decides. A 422 sends error.details as a list, one item per field,
  // e.g. [{ "loc": ["body", "plate"], "msg": "…", "type": "…" }] (backend/app/main.py)
  type FieldError = { loc: (string | number)[]; msg: string; type: string };
  for (const { loc, msg } of body.error.details as FieldError[]) {
    form.setError(String(loc.at(-1)) as FieldPath<TruckForm>, { message: msg });
  }
  ```
