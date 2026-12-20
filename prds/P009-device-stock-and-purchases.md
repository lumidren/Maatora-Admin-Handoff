# P009 — Device stock and purchases

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend), using the owner's answers. Updated 19 Dec 2026 while designing the database schema: fault fields, restore target status, non-deletable purchases, and text limits (rule 8).

## Decision

One Device stock area, with a Fault devices tab and a Purchase history, is the single source of truth for every device we own.

## Business rules

1. Every device has its own Device ID, serial number and model. The ID and serial never repeat, even after archiving, and it's the same record whether the device is in stock or in a truck.
2. A device is always In stock, Installed, Fault or Archived. Only In stock devices can be installed.
3. A device goes to Fault when someone uses **Report fault** in a company's tab (P007), or when an admin marks it in stock. Marking an installed device ends its installation first, exactly like **Report fault**, and creates the same alert (P014). **Mark repaired** puts it back In stock.
4. An installed device can't be archived. Archived devices are hidden but can be restored.
5. Device stock has three tabs: All devices, Fault devices and Purchase history.
6. A purchase is for one model only. It records the purchase date (not in the future), model, quantity, who bought it and who received it (both typed as full names, not restricted to admins). Supplier, total cost (in EGP) and a receipt PDF (up to 10 MB) are optional.
7. Devices from a purchase can be registered a few at a time, but never more than its quantity, and a purchase's quantity can't be lowered below the number already registered. A company's Devices tab shows which purchase each device came from (P007).
8. While a device is in Fault, its fault date and required fault note (1 to 500 characters) are kept on the device and cleared when marked repaired or archived (any company alert keeps its own copy, P014). Restoring an archived device puts it back In stock. Purchases can never be deleted. Device ID, serial number, model, bought by, received by and supplier are 1 to 100 characters.

## Acceptance criteria

- [ ] When you record a purchase of 2 units, you can register 1 device now and 1 later. A third is refused, and so is a repeated ID or serial.
- [ ] When you install a device, stock shows it as Installed, with the company and the truck plate.
- [ ] When you report a fault on it from the company's tab, it appears in Fault devices, and Mark repaired brings it back.
- [ ] You can't archive a device while it's installed.
- [ ] A purchase with a future date or two models won't save, and saving with no cost or with a cost in EGP both work.

## Open questions

None currently.
