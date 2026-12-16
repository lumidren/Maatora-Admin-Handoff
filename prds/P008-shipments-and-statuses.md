# P008 — Shipments and their statuses

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend), using the owner's answers. Updated 13 Dec 2026 while planning the Shipments tasks: shipment codes, temperature range, route length, cancel reason (rule 12) and list order (rule 13).

## Decision

Admins create shipments, either as a Draft with or without a company, and move them through five statuses without ever double-booking a truck or driver.

## Business rules

1. A shipment is always in one of five statuses: Draft, Planned, In Progress, Completed or Cancelled. Every shipment gets its own code, such as S-101.
2. A Draft can be saved without a company, but then it can't have a truck or driver yet. A Draft can use an Inactive company, with a warning, but it can't become Planned until the company is Active.
3. To become Planned, a shipment needs an Active company, that company's own truck and driver, a route (where it starts from and where it's going, each typed as text), temperature limits (minimum not above maximum), and a planned start before the planned end.
4. A truck or driver can only be on one Planned or In Progress shipment at a time. If two admins book the same one at once, only one save goes through.
5. The allowed moves are: Draft → Planned or Cancelled; Planned → Draft, In Progress or Cancelled; In Progress → Completed or Cancelled. Completed and Cancelled are final.
6. Cancelling needs a reason, and records who cancelled and when.
7. While a shipment is Planned or In Progress, its truck or driver can be swapped.
8. If a truck or driver on a busy shipment is deleted, they stay on it marked Archived, and the admin swaps them or cancels the shipment. A Planned shipment can't move to In Progress while its truck or driver is Archived.
9. Shipment lists have a Refresh button and never update by themselves. Live data is covered in P011.
10. A truck doesn't need a device for its shipment to be Planned or to start; the shipment just shows "No device installed".
11. Everything can be edited in Draft and Planned. In Progress, only the truck or driver can be swapped. Completed and Cancelled can't be edited.
12. Codes run S-101, S-102 and so on, and are never reused. Temperature limits are between −40 and +40 °C, with one decimal at most. Origin and destination are each 2 to 100 characters, in any language. A cancel reason is 2 to 200 characters.
13. Shipment lists show the newest shipment first.

## Acceptance criteria

- [ ] You can save a Draft with no company, but it won't move to Planned while fields are missing.
- [ ] A Draft with an Inactive company saves with a warning, and won't move to Planned.
- [ ] When the same truck is booked twice at the same moment, one save fails.
- [ ] When you start and then complete a shipment, the real start and end times are recorded and the truck is free again.
- [ ] When you cancel with a reason, the screen shows who cancelled, when and why.
- [ ] A Planned shipment whose truck was deleted can't be started until the truck is swapped.
- [ ] On an In Progress shipment, only the truck and driver can be changed.
- [ ] The first shipment gets code S-101 and the next S-102. A limit of −41 °C or 2.55 °C, or a one-letter origin, won't save.

## Open questions

None currently.
