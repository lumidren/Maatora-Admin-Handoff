# P014 — Device alerts

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), from the owner's request for alerts about faulty devices. Not built yet.

## Decision

Each company has an Alerts tab listing its devices that went into Fault.

## Business rules

1. Each device that goes into Fault from one of the company's trucks gets one alert, whether someone used **Report fault** in the company's tab (P007) or marked it Fault in stock while it was installed (P009).
2. An alert shows the Device ID, the truck plate, the date and the fault note, and links to the device in stock.
3. Temperature and offline problems only show inside the live shipment (P011), where they're called warnings, so they're never confused with these alerts.
4. An admin can acknowledge an alert, which records who acknowledged it and when.
5. Alerts only show in the dashboard; nothing is sent outside it in this release.
6. An alert is marked Resolved when its device is repaired or archived. Resolved alerts stay in the tab under a Resolved filter, so their history isn't lost.

## Acceptance criteria

- [ ] When you report a fault on MT-0043 from Company A, an alert appears in Company A's Alerts tab, and in no other company's.
- [ ] When you acknowledge it, the alert shows your name and the time.
- [ ] When MT-0043 is marked repaired, its alert moves to the Resolved filter.
- [ ] A temperature outside the limits doesn't add anything to the Alerts tab.

## Open questions

None currently.
