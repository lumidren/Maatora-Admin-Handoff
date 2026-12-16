# P013 — Activity log

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI) from the owner's request to "log everything". Not built yet.

## Decision

Everything an admin does is written to a log that nobody can change, and admins read it on an Activity log page.

## Business rules

1. The log records sign-ins and sign-outs, every failed sign-in (with the email that was typed), every add, edit, delete and restore, every install and removal, every status change, and every time someone opens live data.
2. The automatic 30-second refreshes aren't logged.
3. Each entry says who did what, to which record, and when.
4. Admins can read the log, but nobody can change or delete it. The database itself refuses changes, not only the screens (T009).
5. When something is edited, the entry keeps the old and the new value of each field that changed.
6. Entries are kept for at least a year. Nothing is removed from the log in this release.
7. Admins read the log on an Activity log page, the 4th place in the top menu (P001, P003), with filters for admin, action, company and dates.
8. Each entry is chained to the one before it, so any change to an old entry, or a missing one, shows up when the chain is checked (T009).

## Acceptance criteria

- [ ] When you sign in, edit a truck, open S-101's live data and sign out, the Activity log page shows four entries, and none for the refreshes.
- [ ] When you change a truck's plate, its entry shows the old and the new plate.
- [ ] A failed sign-in adds one entry, with the email that was typed.
- [ ] Filtering by one admin shows only that admin's entries.
- [ ] There's no way to edit or delete a log entry.

## Open questions

None currently.
