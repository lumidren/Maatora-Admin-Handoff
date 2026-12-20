# P005 — Trucks: add, edit, delete

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answers.

## Decision

Admins add, edit and archive a company's trucks, and a truck only ever works for its own company.

## Business rules

1. A truck has a plate, a model and a note. The plate is required and must follow the Egyptian format: 1 to 3 Arabic letters and 1 to 4 digits, with spaces ignored. It can't be used by another active truck in any company. Plates are compared without spaces, and Arabic and Western digits count as the same (٣ and 3), so one plate can't be added twice by typing it differently (T007).
2. A truck never moves to another company. To move it, archive it and add it again under the new company.
3. A truck can only be booked on its own company's shipments, and never on two Planned or In Progress shipments at once.
4. If you delete a truck that's on a Planned or In Progress shipment, you're asked "Are you sure?". If you say yes, the truck stays on that shipment marked Archived, and you then swap it or cancel the shipment (P008).
5. Deleting a truck archives it. Archived trucks are hidden, but "Show archived" lets you bring one back.
6. A truck with a device installed can't be deleted; remove the device first (P007). Removing it ends the live data of an In Progress shipment, so on one, swap the truck first (P008).
7. Restore is refused if another active truck now uses the same plate.
8. Plates are shown in Arabic, as on the truck, inside the English layout (P012). As on the truck, each letter is shown on its own with a small space after it, then the digits (`ا ب ج 1234`); they are still saved and searched without spaces (`ابج1234`). *(Display rule clarified by lumidren, 20 Dec 2026.)*

## Acceptance criteria

- [ ] When you add a valid truck, it shows only in Company A. A missing or wrong-format plate is refused, and so is a plate another truck already uses, even if it's typed with different spaces or digits.
- [ ] When you delete a truck with past shipments, it leaves the list but the shipments keep it, and Restore brings it back.
- [ ] Deleting a truck that has a device installed is refused until the device is removed.
- [ ] When you delete a truck on a Planned or an In Progress shipment, you get the alert. If you say yes, the shipment shows the truck as Archived, with options to swap or cancel.
- [ ] When an archived truck's plate has been given to a new truck, Restore is refused with a message saying so.
- [ ] When two admins book the same truck at the same moment, only one save goes through.

## Open questions

None currently.
