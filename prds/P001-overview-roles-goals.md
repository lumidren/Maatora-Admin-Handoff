# P001 — Overview, roles, goals

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend), using the owner's answers.

## Decision

We're building one internal dashboard, in English, where Maatora admins run everything: companies, fleets, shipments, device stock, stats and live data.

## Business rules

1. There's one role, Admin, and admins can do everything. Customers, drivers and installers don't get accounts.
2. The dashboard covers companies, their trucks, drivers and devices, shipments with live data, our device stock, 7-day stats, alerts and an activity log.
3. It's a new system of its own, and for the demo it runs on a local machine.
4. Everything is saved in a real database. Until real devices are connected, the device readings are sample data that Omar generates.
5. Deleting something archives it. Anything with history is kept archived for good: shipments, installations, log entries, devices (their IDs never repeat, P009), and any truck or driver that was ever on a shipment or had a device. Any other archived record is removed for good 90 days after it was archived (T009).
6. One company's data never shows up inside another company's view.
7. After signing in, you land on the Companies list.

## Acceptance criteria

- [ ] When you sign in, everything is in English, you land on the Companies list, and the menu shows Companies, Shipments, Device stock and Activity log.
- [ ] When you add a record and reload the page, it's still there.
- [ ] When you delete a truck that has past shipments, it leaves the list, but those shipments still show it, and it's still under "Show archived" after 90 days.
- [ ] A truck that was never used and was archived more than 90 days ago is gone for good.
- [ ] When you open Company A, you never see anything that belongs to Company B.

## Open questions

None currently.
