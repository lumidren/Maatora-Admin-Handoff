# Maatora Owner Questions & Answers (`OWNER-ANSWERS.md`)

> **Source:** `Maatora owner questions.docx` (from `lumidren`, 10 Dec 2026; owner replies received 11 Dec 2026)  
> **Scope:** Full Markdown record of the owner's replies so both `UI` (`lumidren`) and `BE` (Omar) — and any AI agent — can check every answer before making PRD, TDR, architecture, database, or code decisions.

---

## 1. Initial 3 Clarifications

| Owner's note | What we needed to know | Owner's answer |
| --- | --- | --- |
| `"Static profile"` (`P004-1`) | Can admins edit the company profile in the dashboard, or is it read-only? | **Can edit** |
| `"Quantity"` per device (`P007-1`) | One device is one unit. Do you mean the quantity on the purchase it came from? | **Quantity on Subscription** |
| `"Delete device"` (`P007-3`) | Remove it from the truck and back to stock, or retire it for good (lost or broken)? | **Back to stocks to `"Fault devices"` tab** |

---

## 2. Team Decision (For Owner's Information)

- **Telemetry for build & demo:** Omar will generate sample telemetry data (truck location, temperature, device status). The 7-day stats (`P010`) and live tracking (`P011`) will run on it. If the owner wants real device data used instead, they will tell us at the meeting.

---

## 3. Shared Questions (Affect the Whole Dashboard)

> **Numbering note:** In [OPEN-QUESTIONS.md](OPEN-QUESTIONS.md), `Q9` is Video specs (omitted from the `.docx`) and `Q10` is Demo hosting (`Q9` in the `.docx`).

| # | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **Q1** | Can a draft (temp) shipment have no company? | Yes, only while it is a Draft. Company, truck and driver are required before it can be planned. | **yes** |
| **Q2** | Who uses the dashboard, and which roles exist? | Maatora staff only. Two roles: Admin (everything) and Viewer (read-only). | **Admin only** |
| **Q3** | Delete a device or truck: hard delete or archive? | Archive. Block hard delete once any history points to it. | **Soft delete, then hard delete after certain time** |
| **Q4** | Live tracking: which data, how often, from where? | Latest position, temperature and device status from the telemetry table, loaded when the admin presses Show, with a manual refresh. No always-on stream. | **From inside the shipment tab, live, every 30 seconds** *(Clarified 2026-12-11: Shipments tab list has a manual Refresh button to fetch from the server; opening a specific active shipment auto-refreshes every 30 seconds.)* |
| **Q5** | How do subscriptions and contracts relate? | Unlinked for now: a contract is a PDF with dates; a subscription has dates, an amount due and its payments. | **Per device, per month** |
| **Q6** | English only, or Arabic and English with right-to-left? | English only: internal staff tool, nine days. | **English only** |
| **Q7** | New, or plugged into the existing system? | Reuse the existing PostgreSQL, FastAPI and EMQX telemetry. | **New system** |
| **Q8** | Which AI tool, and where do skills live? | Claude Code: `.claude/skills/`, with a copy in `skills/`. | **`.claude/skills/`** |
| **Q9** *(Q10 in repo)* | Demo hosting: local machine or a server? | Local machine. | **Local machine** |

---

## 4. P004 — Company Profile and Contract

> Each customer company's tab has a profile that shows its join date, contact information, the person we contracted, its contract and its subscriptions.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P004-1** | The owner called the profile "static". Can an admin create and edit it in the dashboard, or is it entered some other way? | Admins create and edit it in the dashboard. "Static" reads as "not live data", and no other tool to enter it is named. | **admin can create and edit it in the dashboard** |
| **P004-2** | What is the join date: the date the contract was signed, the contract start date, or the day the company was added to the dashboard? | A date the admin enters, because existing customers joined before the dashboard existed. | **Add 2 field one for when the contract was signed and other for the contract start date** |
| **P004-3** | Which contact fields do we keep, and which are required? | One contact person: name, phone and email required; address optional. | **All fields** |
| **P004-4** | Is "the person we contracted" the customer's signatory, or the Maatora staff member who signed the deal? | The customer's signatory, stored as a name on the contract (the deck's "contractor" field). | *(blank)* |
| **P004-5** | One contract per company, or several over time (renewals)? | Several, newest first, because the reference model keeps contracts in their own table with dates. | **Several** |
| **P004-6** | Is the contract PDF required? Which files and sizes are accepted? | PDF only, up to 10 MB, optional while the contract is not yet signed. | **Yes, max 10 MB** |
| **P004-7** | What is one subscription: one per company, per truck or per device? Which billing period and currency? | One per company with a start and end date, amount due in Egyptian pounds (EGP). Billing period comes with Q5. | **Stay open until we decide in future** |
| **P004-8** | Who records payments, with which fields, and does the profile show what is still unpaid? | An admin records amount and date for each payment; the profile shows paid and remaining per subscription. | **Admins** |
| **P004-9** | The reference model has an "active" flag on companies. What does an inactive company mean for its profile? | It stays viewable and is clearly marked Inactive. What it blocks (new shipments, listing) belongs to P003 and P008. | **Active companies are those who are already paying right now** |

---

## 5. P005 — Trucks: Add, Edit, Delete

> Admins add, edit and delete a company's trucks inside that company's tab, and a truck is only ever used for its own company.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P005-1** | Which truck details do we keep besides the license plate, and which are required? | Plate required; model and a free note optional. | **Keep all the details** |
| **P005-2** | Is the plate typed freely, or checked against the Egyptian plate format (Arabic letters and digits)? | Free text up to 15 characters, compared without spaces or letter case. | **checked against the Egyptian plate format** |
| **P005-3** | Must a plate be unique across all companies, or only within one company? | Unique across all active trucks: one physical truck has one plate. | **Must be unique** |
| **P005-4** | Can a truck move from one company to another? | No. Archive it and add it again under the new company, so the old company's history stays correct. | **Archive it and add it again under the new company** |
| **P005-5** | A truck still has a device installed. Can it be deleted? | No. The admin removes the device first (P007), so we always record who removed it and when. | **Admin can remove devices** |
| **P005-6** | A truck is on a shipment that is planned or in progress. Can it be deleted? | No, deletion is blocked until that shipment is finished or the truck is swapped out. | **Yes admin can , but it give him an alert for the shipment state and then he said yes or no** |
| **P005-7** | Are archived trucks visible, and can they be restored? | Hidden by default, shown with a "Show archived" switch, and restorable by an admin. | **Hidden be default and are restoreable** |

---

## 6. P006 — Drivers: Add, Edit, Delete

> Admins add, edit and delete a company's drivers inside that company's tab, and a driver is only ever used for their own company.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P006-1** | Q3 asks about devices and trucks only. When a driver has past shipments, is the driver archived or erased? | Same as Q3: archive and block a hard delete, so past shipments still show who drove. | **Archived** |
| **P006-2** | Are name and phone both required? Do we keep anything else (national ID, licence number and expiry)? | Name and phone required, nothing else. | **Both required** |
| **P006-3** | Which phone format: Egyptian mobile numbers only, or any international number? | Egyptian mobile: 11 digits starting with 01, shown as typed and stored with +20. | **International** |
| **P006-4** | Must a phone number be unique? Across all companies or within one company? | Unique among a company's active drivers, so the same person can still be a driver for two companies (see P006-5). | **Unique** |
| **P006-5** | Can one person drive for two companies? | Yes, as two separate driver records, one per company. | **Yes** |
| **P006-6** | Is a driver tied to a fixed truck, or picked per shipment? | Picked per shipment. The reference model has no driver-to-truck link. | **Driver is tied to shipment** |
| **P006-7** | A driver is on a shipment that is planned or in progress. Can the driver be deleted? | No, deletion is blocked until that shipment is finished or the driver is swapped out. | **Yes** |
| **P006-8** | Do drivers sign in to anything in this project? | No. The dashboard is for Maatora staff only (Q2); a driver app is out of scope. | **No, the dashboard is for admins only** |

---

## 7. P007 — Devices and Installation History

> A company's tab lists the monitoring devices fitted in its trucks, and every installation is recorded against the same device record that exists in our stock, with who installed it and when.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P007-1** | The owner listed "quantity" per device, but one device is one unit. Does "quantity" mean how many units came in the same purchase? | Yes: show the purchase's quantity next to the purchase date, taken from the stock purchase record (P009), so there is one source of truth. | **How many units** *(top table also says: "Quantity on Subscription")* |
| **P007-2** | What does "add a device to a company" mean: installing a stock device in one of its trucks, or can a company hold a device that is not in a truck yet? | Only by installing it in a truck. A company's devices are the ones installed in its trucks, plus their history. | **installing a stock device in one of its trucks** |
| **P007-3** | What does "delete a device" in a company's tab mean: take it out of the truck and back to stock, or retire it for good (lost, broken)? | Two separate actions: "Remove from truck" ends the installation and returns it to stock; retiring a device is a stock action (P009) that archives it (Q3). | **Mean put it in a tab in stock named “Fault devices”** |
| **P007-4** | Is the installer typed each time (name and phone), or picked from a saved list of technicians? | Typed each time, both required, phone in the same format as drivers (P006-3). | **Typed each time** |
| **P007-5** | Is the installation date typed by the admin, or the moment the admin saves? | Typed by the admin, today by default, never in the future. | **Typed by the admin** |
| **P007-6** | Do we also record who removed a device? The reference model has no field for it. | Yes, name and phone like the installer, so the history answers "who touched this device" both ways. | **yes** |
| **P007-7** | Which stock states allow an install (for example, not when faulty)? | Only a device whose stock state is "in stock" can be installed. The state names come from P009. | **In stock** |
| **P007-8** | Moving a device from one truck to another: one "move" action, or remove then install? | Remove, then install: two history rows, each with its own person and date. | **Remove then install** |
| **P007-9** | The reference model has both a device code and a serial number. Which one is "the device ID" on screen? | The code, with the serial shown under it. | **Device ID** |

---

## 8. P010 — Company Activity, Last 7 Days

> Each company's tab shows stats about that company's activity over the last 7 days.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P010-1** | Which stats does the owner want to see? | Four: shipments by status; temperature readings outside a shipment's limits; trucks that sent data, per day; devices online and offline. | **Four** |
| **P010-2** | "Last 7 days": the last 7 × 24 hours ending now, or the last 7 calendar days including today? In which time zone? | The last 7 calendar days including today, in Cairo time, with the dates written on screen. | **7 days, however you want to show it, all okay** |
| **P010-3** | Numbers only, a chart, or both? | One number card per stat, plus one bar chart with a bar per day. | **both** |
| **P010-4** | Are the stats worked out when the tab opens, or do they update by themselves? | When the tab opens, with a Refresh button. Live data is P011's job. | **Have to click on refresh button** |
| **P010-5** | Should an admin be able to pick another range (30 days, a custom range)? | No, 7 days only, as the owner asked. Can be added later. | **No , when he open the company itself he can see all its history** |
| **P010-6** | What does a company with no activity in the 7 days show? | Zeros and a short "No activity in the last 7 days" line, never an error. | **No activity in the last 7 days** |
| **P010-7** | Does the device data include door openings or stops, so they can be counted too? | Ask Omar what the existing telemetry holds before promising it; add it to P010-1 only if it exists. | **No the admin panel should include alerts about devices only** |

---

## 9. P011 — Live Data Tracking, on Request

> Inside a company's tab, an admin can ask to see that company's current device data; it is loaded when asked for, not streamed all the time.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P011-1** | One request shows all the company's trucks at once, or one truck or shipment at a time? | All of the company's trucks that have a device, in one list, plus their positions on a map. | *(blank)* |
| **P011-2** | After the admin asks, does the view keep updating, or is it one snapshot with a refresh button? | One snapshot with a Refresh button, as we recommend for Q4. | **Refresh button** *(list view; see Q4 for 30s auto-refresh inside a specific shipment)* |
| **P011-3** | When a device has sent nothing recently, what is shown, and after how long is it "offline"? | Show the time of its last reading, and mark it Offline after 10 minutes with no data. | **Not decided** |
| **P011-4** | Should a temperature outside the shipment's limits be highlighted? | Yes, using the limits on the truck's current shipment. | **yes** |
| **P011-5** | Only trucks on an active shipment, or every truck that has a device fitted? | Every truck with a device fitted, so a parked truck with a running reefer can be checked too. | **Only active** |
| **P011-6** | Truck location is a driver's personal data. Do we keep a record of which admin looked at live data, and when? | Yes, a simple log of who asked and when. | **Yes , in logs** |

---

## 10. P012 — Language and Accessibility

> The owner decides before the design system is final whether the dashboard is English only or Arabic and English; if Arabic is in, right-to-left is built in from day one.

| ID | Question | Our recommendation | Owner's answer |
| --- | --- | --- | --- |
| **P012-1** | If both languages are in: which is the default, and is the choice remembered for each admin? | English by default, remembered per admin after sign-in. | **English only** |
| **P012-2** | Which accessibility level do we aim for? | WCAG 2.2 level AA. | *(blank)* |
| **P012-3** | Must every function work with the keyboard only? | Yes: every button, form, tab and dialog reachable and usable by keyboard, with a visible focus ring. | *(blank)* |
| **P012-4** | Which screen sizes must work? | Desktop and laptop first, still usable at 1024 px wide and at 200% browser zoom. Phone layout out of scope. | *(blank)* |
| **P012-5** | Dates, times, numbers and units: which format? | Western digits, dates as "10 Dec 2026", 24-hour Cairo time, temperature in °C, distance in km, money in EGP. | *(blank)* |

---

## 11. Still Open / Needs Clarification

- **Q3:** Retention period before soft-deleted records are hard-deleted, and how records with shipment/installation history are handled.
- **Q5 vs P004-7:** `Q5` says "Per device, per month", while `P004-7` says "Stay open until we decide in future".
- **Q9 (in [OPEN-QUESTIONS.md](OPEN-QUESTIONS.md)):** Video length, language, and format (not included in `.docx`).
- **P004-4:** Blank (customer's signatory vs Maatora staff member).
- **P005-8:** Present in [OPEN-QUESTIONS.md](OPEN-QUESTIONS.md) range, not included in `.docx`.
- **P007-1:** Top table says "Quantity on Subscription", bottom row says "How many units".
- **P011-1:** Blank (all trucks at once vs per-shipment; see Q4).
- **P011-3:** "Not decided" (offline timeout threshold; proposed 10 minutes).
- **P012-2 to P012-5:** All blank (accessibility, keyboard-only, screen sizes, date/time/unit formats).
