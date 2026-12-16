# Maatora admin dashboard product decisions

One PRD per decision. Status is **Assumed** until lumidren, Omar or the owner marks it **Accepted**. The owner's answers are kept in OWNER-ANSWERS.md, every question the PRDs had, with its answer, is in [ANSWERED-QUESTIONS.md](ANSWERED-QUESTIONS.md).

All fourteen PRDs were reviewed and updated on 12 Dec 2026, together with the TDRs. That day the team also confirmed the suggested answer to every open question, and each answer was written into its PRD's rules, so no PRD has an open question now. No status was changed: they are all still **Assumed** until marked **Accepted**.

## Index

| PRD | Decision | Written by | Status |
| --- | --- | --- | --- |
| [P001](P001-overview-roles-goals.md) | One English-only dashboard for Maatora admins, on real records. | Omar (backend) | Accepted |
| [P002](P002-admin-auth-and-access.md) | Every screen needs a signed-in, active admin; no sign-up. | Omar (backend) | Accepted |
| [P003](P003-company-directory-and-tabs.md) | A searchable company list; each company has seven tabs. | Omar (backend) | Accepted |
| [P004](P004-company-profile-and-contract.md) | Admins edit each company's profile, contracts and subscriptions. | lumidren (UI) | Accepted |
| [P005](P005-trucks.md) | Admins add, edit and archive trucks; a truck serves only its company. | lumidren (UI) | Accepted |
| [P006](P006-drivers.md) | Admins add, edit and archive drivers; picked per shipment. | lumidren (UI) | Accepted |
| [P007](P007-devices-and-installations.md) | One device record from stock to truck, with full history. | lumidren (UI) | Accepted |
| [P008](P008-shipments-and-statuses.md) | Shipments move through five statuses without double booking. | Omar (backend) | Accepted |
| [P009](P009-device-stock-and-purchases.md) | Device stock, Fault devices and purchases in one place. | Omar (backend) | Accepted |
| [P010](P010-company-activity-7-days.md) | Four 7-day stats per company, on open and Refresh. | lumidren (UI) | Accepted |
| [P011](P011-live-tracking.md) | Lists on Refresh; live data every 30 s inside an In Progress shipment. | lumidren (UI) | Accepted |
| [P012](P012-language-and-accessibility.md) | English only, built to WCAG 2.2 AA. | lumidren (UI) | Accepted |
| [P013](P013-activity-log.md) | Every admin action is logged. | lumidren (UI), for Omar to review | Accepted |
| [P014](P014-device-alerts.md) | A company Alerts tab for devices in Fault. | lumidren (UI) | Accepted |

## Format

Every PRD has the same five sections:

- **Status:** a short line.
- **Decision:** one sentence.
- **Business rules:** short and numbered.
- **Acceptance criteria:** checks you can click through.
- **Open questions:** a numbered list, each written as "Question? We suggest …", or "None currently."

