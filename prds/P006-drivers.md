# P006 — Drivers: add, edit, delete

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answers. Updated 13 Dec 2026 while planning the Drivers task: name length, how the phone is shown, search and order (rules 6 and 7).

## Decision

Admins add, edit and archive a company's drivers, and a driver is picked for each shipment of their own company.

## Business rules

1. A driver needs a full name and a phone number. The phone can be from any country and is saved with its country code. If no country code is typed, Egypt (+20) is assumed.
2. Two active drivers in the same company can't share a phone. The same person can still drive for two companies, as two separate records.
3. Drivers don't sign in to anything.
4. Booking, double booking, deleting a busy driver and archiving all work the same as for trucks (P005).
5. Restore is refused if another active driver in the same company now uses the same phone.
6. A full name is 2 to 60 characters, in any language. The phone is shown exactly as it's saved, for example +201001234567.
7. The Drivers tab lists drivers by name, A to Z, and its search finds part of a name or part of a phone, typed with or without spaces or +20.

## Acceptance criteria

- [ ] When you add one driver with a +20 number and another with a +966 number, both are saved with their country codes. A driver without a phone won't save.
- [ ] A phone typed as 0100 123 4567, with no country code, is saved and shown as +201001234567.
- [ ] A one-letter name, or a name over 60 characters, won't save.
- [ ] The same phone twice in Company A is refused, but the same phone in Company B is fine.
- [ ] When you delete a driver on a Planned or an In Progress shipment, you get the alert. If you say yes, the shipment shows the driver as Archived, with options to swap or cancel.

## Open questions

None currently.
