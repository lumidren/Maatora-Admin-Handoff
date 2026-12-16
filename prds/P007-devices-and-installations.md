# P007 — Devices and installation history

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answers.

## Decision

A company's devices are the stock devices installed in its trucks. Each device keeps one record and one Device ID from stock to truck, with its full history.

## Business rules

1. Each device row shows its Device ID, model, the purchase it came from (its date and how many units it had, P009), and who installed it.
2. Only devices that are In stock can be installed, and only into an active (not archived) truck. Installing never creates a new device.
3. Installing records the truck, the installer's name and phone, and the date, which the admin types. The date can't be in the future, before the device's purchase date, or before the device was last removed from a truck.
4. A device can only be in one truck at a time, and a truck holds one device at a time. To move a device, remove it first, then install it again.
5. **Remove from truck** records who removed it and the removal date, which the admin types. The date can't be in the future or before the installation date. The device goes back to In stock.
6. **Report fault** ends the installation and sends the device to the Fault devices tab in stock (P009). The button was called **Delete device** before; it was renamed because the device isn't deleted.

## Acceptance criteria

- [ ] When you install MT-0042, it shows in Company A and as Installed in stock, and the total number of devices doesn't change.
- [ ] If you try to install MT-0042 in a second truck while it's still installed, it's refused, and so is a second device in the same truck.
- [ ] When you remove it and install it again, its history shows both installations, with who and when.
- [ ] An installation or removal date in the future, or an installation date before the device's last removal, is refused.
- [ ] When you report a fault on MT-0043, it shows up in Fault devices with the same ID.

## Open questions

None currently.
