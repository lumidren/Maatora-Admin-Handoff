# P003 — Company directory and tabs

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend), using the owner's answers. Updated 19 Dec 2026 while designing the database schema: unique company name and length limit (rule 11).

## Decision

Companies is a list you can search, and opening a company shows seven tabs about that company only.

## Business rules

1. The top menu has four places: Companies, Shipments, Device stock and Activity log (P013).
2. Each row in the list shows the company's name, whether it's Active or Inactive, its contract signed and start dates (from its profile, P004), its contact, and how many trucks, drivers, devices and active shipments it has.
3. You can search by company name, contact or contractor (the signatory named on any of its contracts, P004), and filter by All, Active or Inactive.
4. An admin sets a company to Active or Inactive by hand (P004).
5. The list shows Active companies first, then A to Z by name, 25 per page.
6. Admins can add a new company from the list, filling in the profile from P004. A contract isn't needed to save it; contracts, each with its signed PDF, are added afterwards.
7. A company can't be deleted, only made Inactive. Inactive doesn't stop admins from editing it; it only stops its shipments from becoming Planned. Its Planned and In Progress shipments carry on as they are.
8. Each company has seven tabs: Profile & Contract, Trucks, Drivers, Devices, Shipments, Activity (7 days) and Alerts.
9. Each tab only ever shows that company's data.
10. If a search finds nothing, you see "No companies match your search". If a company doesn't exist, you see "Company not found".
11. A company name is 1 to 100 characters and must be unique across all companies, ignoring capital letters.

## Acceptance criteria

- [ ] When you search or filter, only matching companies show, and Clear filters brings the full list back.
- [ ] When you add a company without a contract and reload, it's in the list and opens.
- [ ] Active companies come first, A to Z, and a 26th company is on page 2.
- [ ] There's no way to delete a company. When you make it Inactive, you can still edit it, a Draft can't move to Planned, and its In Progress shipment carries on.
- [ ] When you go through Company A's seven tabs, none of Company B's data appears.

## Open questions

None currently.
