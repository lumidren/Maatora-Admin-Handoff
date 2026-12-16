# Open questions for the owner

Our questions to the owner, his answers, and the team's own decisions. Each answer is turned into a rule in the PRD it affects; only Q9 (the videos) is still open.

| # | Question | Our recommendation | Owner's answer | Date |
| --- | --- | --- | --- | --- |
| Q1 | Can a draft (temp) shipment have no company? | Yes, only while it is a Draft. Company, truck and driver are required before it can be planned. | Yes. | 2026-12-11 |
| Q2 | Who uses the dashboard, and which roles exist? | Maatora staff only. Two roles: Admin (everything) and Viewer (read-only). | Admin only (no Viewer role). | 2026-12-11 |
| Q3 | Delete a device or truck: hard delete or archive? | Archive. Block hard delete once any history points to it. | Soft delete, then hard delete after a certain time. *(Resolved 2026-12-12 in `P001`, `T009`, `ANSWERED-QUESTIONS.md`: 90-day purge for unused archived trucks/drivers; records with history stay archived forever.)* | 2026-12-11 |
| Q4 | Live tracking: which data, how often, from where? | Latest position, temperature and device status from the telemetry table, loaded when the admin presses Show, with a manual refresh. No always-on stream. | From inside the shipment tab, live, every 30 seconds. *(Clarified: Shipments tab list uses a manual Refresh button to fetch from the server; opening a specific active shipment auto-refreshes live data every 30 seconds. Active shipments only per P011-5; log viewer access per P011-6.)* | 2026-12-11 |
| Q5 | How do subscriptions and contracts relate? | Unlinked for now: a contract is a PDF with dates; a subscription has dates, an amount due and its payments. | Per device, per month. *(Resolved 2026-12-12 in `P004`, `ANSWERED-QUESTIONS.md`: auto-created on install and auto-ended on removal/fault in EGP, read-only until payments/pricing are decided.)* | 2026-12-11 |
| Q6 | English only, or Arabic and English with right-to-left? | English only: internal staff tool, nine days. | English only (no Arabic / RTL). | 2026-12-11 |
| Q7 | New, or plugged into the existing system? | Reuse the existing PostgreSQL, FastAPI and EMQX telemetry. | New system. *(Device readings for build & demo use Omar's sample telemetry data per team decision.)* | 2026-12-11 |
| Q8 | Which AI tool, and where do skills live? | Claude Code: `.claude/skills/`, with a copy in `skills/`. | `.claude/skills/` (synced with `skills/`). | 2026-12-11 |
| Q9 | Videos: length, language and format? | Phase 1: one video, about 15 minutes, English, screen recording with voice. Phase 2: walkthrough and demo, about 15 minutes each. | *(Not answered yet — omitted from owner's reply.)* | |
| Q10 | Demo hosting: local machine or a server? | Local machine. | Local machine. | 2026-12-11 |

## PRD questions, answered 12 Dec 2026

All **44** PRD questions (including 9 added during the 12 Dec review) are answered and written into the rules of `P001`–`P014`, so no PRD has open questions left. The complete numbered record lives in [ANSWERED-QUESTIONS.md](ANSWERED-QUESTIONS.md).

### Team decisions, 2026-12-12 (adopted across `P001`–`P014` and `T001`–`T009`)

1. **Live data (Q4):** Two levels kept (`P008`, `P011`, `T005`) — manual Refresh on lists and 7-day stats (no focus/reconnect refetch, `T001`), and 30-second auto-refresh inside an open In Progress shipment.
2. **Deleting a truck or driver on a Planned or In Progress shipment:** Yes/No alert (`409 CONFIRM_REQUIRED` → `?confirm=true`), record stays on the shipment marked Archived, and admin swaps it or cancels (`P005`, `P006`, `P008`); a Planned shipment cannot start while its truck or driver is Archived.
3. **Offline time (P011-3):** 4 minutes without a reading (`DEVICE_OFFLINE_MINUTES=4`, `P011`, `T005`).
4. **7-day stats:** load on open, then change only on Refresh (`P010`, `T005`).
5. **Activity log & live openings:** Single immutable, hash-chained `activity_log` (`P013`, `T009`) enforced by `maatora_app` role + DB trigger; live-data openings are detected server-side via `live_view_visits` (`?opened=true` or >90s gap) and logged as `live_data.opened`; automatic 30-second polls are not logged (`P011`, `T005`).
6. **Device faults & Alerts:** Company-tab **Delete device** renamed **Report fault** (`P007`, `T003`); a 7th company tab, **Alerts**, tracks Fault alerts with Acknowledge and Resolved filter (`P003`, `P014`).
7. **Soft delete & retention:** Archiving uses `archived_at`/`archived_by`; unused archived trucks/drivers are purged after 90 days by a daily lifespan job, while records with history stay archived forever (`P001`, `T009`).

### Owner replies on company-side PRDs (2026-12-11)

Kept word for word as the owner gave them. Where he left something blank or unclear (P004-4, P007-1, P011-1, P011-3, P012-2 to P012-5), the team settled it on 12 Dec 2026; the result is in the PRDs and in [ANSWERED-QUESTIONS.md](ANSWERED-QUESTIONS.md).

- **P004 (Company profile & contract):** `P004-1` Admin can create & edit profile in dashboard · `P004-2` Add 2 date fields: contract signed date + contract start date · `P004-3` Keep all contact fields · `P004-4` *(blank)* · `P004-5` Several contracts · `P004-6` PDF required, max 10 MB · `P004-7` "Stay open until we decide in future" *(see Q5)* · `P004-8` Admins record payments · `P004-9` Active companies = those paying right now.
- **P005 (Trucks):** `P005-1` Keep all details · `P005-2` Validate against Egyptian license plate format · `P005-3` Plate must be unique · `P005-4` Archive and re-add under new company · `P005-5` Admin can remove devices · `P005-6` Deleting a truck on a planned/active shipment is allowed after showing a shipment-state alert with Yes/No confirmation · `P005-7` Hidden by default and restorable.
- **P006 (Drivers):** `P006-1` Archived · `P006-2` Both name and phone required · `P006-3` International phone format · `P006-4` Unique · `P006-5` Yes (can drive for two companies) · `P006-6` Driver is tied to shipment · `P006-7` Yes (can be deleted on planned/in-progress shipment) · `P006-8` No, dashboard is for admins only.
- **P007 (Devices & installations):** `P007-1` "Quantity on Subscription" / "How many units" *(clarify subscription vs purchase batch quantity)* · `P007-2` Add device = installing a stock device in one of its trucks · `P007-3` "Delete device" moves it back to stock into a `"Fault devices"` tab · `P007-4` Installer typed each time · `P007-5` Installation date typed by admin · `P007-6` Yes, record who removed it · `P007-7` Only `"In stock"` devices can be installed · `P007-8` Remove then install · `P007-9` Show Device ID.
- **P010 (Company activity, 7 days):** `P010-1` All four stats · `P010-2` 7 days, any clear presentation is OK · `P010-3` Both number cards and chart · `P010-4` Load on clicking Refresh button · `P010-5` No custom range on 7-day view (full history visible when opening the company itself) · `P010-6` Show `"No activity in the last 7 days"` · `P010-7` No door/stop counts — admin panel includes alerts about devices only.
- **P011 (Live tracking):** `P011-1` *(blank)* · `P011-2` Refresh button (list view; see Q4 for 30s auto-refresh inside a specific shipment) · `P011-3` Not decided (offline threshold) · `P011-4` Yes, highlight out-of-range temperatures · `P011-5` Only active shipments · `P011-6` Yes, record viewer access in logs.
- **P012 (Language & accessibility):** `P012-1` English only · `P012-2` to `P012-5` *(blank — WCAG level, keyboard-only, screen sizes, date/unit formats)*.
