# Answered questions

Every question the PRDs had open, with its answer. Each one was written into the rules of its PRD. No question is open now.

## [P001 — Overview, roles, goals](P001-overview-roles-goals.md)

1. How long do we keep archived records before removing them for good? We suggest 90 days, and keeping anything with history archived.
2. Which screen should open right after sign-in? We suggest the Companies list.

## [P002 — Admin authentication and access](P002-admin-auth-and-access.md)

1. Should we lock sign-in after repeated wrong passwords? We suggest a 15-minute lock after 5 wrong tries in a row (it would be added to T004).
2. Do we need a screen for managing admins? We suggest not; admins are created during setup.
3. Do we need "Forgot password"? We suggest not, for this release.
4. Should admins have a full name? We suggest yes, required, so logs show a real name.
5. What should the password rule be? We suggest at least 10 characters, with a letter and a number.

## [P003 — Company directory and tabs](P003-company-directory-and-tabs.md)

1. Is a company set to Active by hand, or worked out from its payments? We suggest by hand, until billing is decided.
2. Can a company be deleted? We suggest not; it can only be made Inactive.
3. How should the list be sorted? We suggest Active companies first, A to Z, 25 per page.
4. Does Inactive stop admins from editing a company? We suggest not; it only stops new Planned shipments.
5. Does a new company need a contract before it can be saved? We suggest not; the profile is enough, and contracts (each with its signed PDF) are added afterwards. *(Added in the 12 Dec 2026 review.)*
6. What happens to a company's Planned and In Progress shipments when it becomes Inactive? We suggest they carry on as they are; Inactive only stops more shipments becoming Planned. *(Added in the 12 Dec 2026 review.)*

## [P004 — Company profile and contract](P004-company-profile-and-contract.md)

1. Is "the person we contracted" the customer's signatory? We suggest yes, saved as a name on the contract.
2. Which currency do we use? We suggest Egyptian pounds (EGP).
3. How do we know a company is paying right now? We suggest an admin sets it by hand, the same as question 1 in P003.
4. When does a subscription start and end? We suggest it starts on the day the device is installed and ends on the day it's removed or goes into Fault (P007), so the subscriptions always match the installed devices. *(Added in the 12 Dec 2026 review.)*

## [P005 — Trucks: add, edit, delete](P005-trucks.md)

1. Does a truck's device have to be removed before the truck is deleted? We suggest yes. On an In Progress shipment that ends its live data, so the admin should swap the truck first (P008).
2. What exactly does a valid plate look like? We suggest 1 to 3 Arabic letters and 1 to 4 digits, ignoring spaces.

## [P006 — Drivers: add, edit, delete](P006-drivers.md)

1. If someone types a phone without a country code, which country do we assume? We suggest Egypt (+20).

## [P007 — Devices and installation history](P007-devices-and-installations.md)

1. Is the removal date typed in by the admin, or taken from the moment they save? We suggest typed in, and not in the future, like the installation date.
2. Can a truck hold more than one device? We suggest not; live data (P011) reads one device per truck. *(Added in the 12 Dec 2026 review.)*
3. Should the button say **Report fault** instead of **Delete device**? We suggest yes, because the device isn't deleted; it goes to Fault devices. *(Added in the 12 Dec 2026 review.)*

## [P008 — Shipments and their statuses](P008-shipments-and-statuses.md)

1. Can a Draft use an Inactive company? We suggest yes, with a warning, but it can't become Planned.
2. Does a truck need a device before its shipment can be Planned? We suggest not; the shipment just shows "No device installed".
3. What is a route? We suggest a place it starts from and a place it goes to, typed as text. *(Added in the 12 Dec 2026 review.)*
4. What can be edited in each status? We suggest everything in Draft and Planned; only swapping the truck or driver in In Progress; nothing in Completed or Cancelled. *(Added in the 12 Dec 2026 review.)*

## [P009 — Device stock and purchases](P009-device-stock-and-purchases.md)

1. Do we record the cost and currency of a purchase? We suggest the cost is optional and in EGP.
2. Can one purchase include several models? We suggest not; one model per purchase.
3. Can devices from a purchase be registered a few at a time? We suggest yes, up to the quantity.

## [P010 — Company activity, last 7 days](P010-company-activity-7-days.md)

1. Is a shipment counted on the day of its planned start? We suggest yes; a Draft with no planned start isn't counted. *(Added in the 12 Dec 2026 review.)*
2. Which stat does the bar chart show? We suggest the shipments for each day, split by status. *(Added in the 12 Dec 2026 review.)*

## [P011 — Live data tracking](P011-live-tracking.md)

1. Should the location also show on a map? We suggest not in this release: coordinates work offline, and a map would need a map package added to T006 first.

## [P012 — Language and accessibility](P012-language-and-accessibility.md)

1. Which accessibility level do we aim for? We suggest WCAG 2.2 AA.
2. Should everything work with just a keyboard? We suggest yes, with a clear focus outline.
3. Which screen sizes must work? We suggest desktops and laptops, down to 1024 px wide and at 200% zoom.
4. How do we show dates and units? We suggest "10 Dec 2026", 24-hour Cairo time, °C, km and EGP.

## [P013 — Activity log](P013-activity-log.md)

1. When something is edited, do we keep the old and new values? We suggest yes.
2. How long do we keep log entries? We suggest at least a year.
3. Where do admins read the log? We suggest an Activity log page with filters. If accepted, it becomes a 4th item in the top menu (P001, P003) and gets its own API route (T003, T009).
4. Should the log prove nobody tampered with it? We suggest yes, by chaining each entry to the one before (T009).

## [P014 — Device alerts](P014-device-alerts.md)

1. Should admins acknowledge alerts? We suggest yes, recording who and when.
2. Should alerts go anywhere outside the dashboard? We suggest not, for now.
3. When does an alert go away? We suggest it's marked Resolved when the device is repaired or archived, and stays in the tab under a Resolved filter, so its history isn't lost.
