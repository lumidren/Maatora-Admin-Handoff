# P011 — Live data tracking

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answers.

## Decision

Shipment lists update when you press Refresh. When you open an In Progress shipment, its live data refreshes by itself every 30 seconds.

## Business rules

1. Every shipment list, both the main one and each company's tab, has a Refresh button and never updates by itself.
2. An open In Progress shipment shows where the truck is (as latitude and longitude), the temperature, the device status, when the reading was taken, and any warnings: temperature outside the limits, Offline, or a warning the device itself sent. These warnings aren't the Alerts tab (P014). It refreshes every 30 seconds while you're looking at it.
3. Only In Progress shipments have live data.
4. A temperature outside the shipment's limits is highlighted.
5. If a device sends nothing for 4 minutes, it shows as Offline, with the time of its last reading.
6. Every time an admin opens a shipment's live data, it's logged. The automatic refreshes aren't. The server decides when a new opening starts, so it's logged even if the page fails to say so (T005).
7. There's no map in this release. The location is shown as latitude and longitude, which works offline; a map would need a map package added to T006 first.

## Acceptance criteria

- [ ] A shipment list doesn't change when the database changes, until you press Refresh, even after you switch to another window and come back.
- [ ] With S-101 open, a new reading of 5.5 °C shows up within 30 seconds, without clicking anything.
- [ ] A reading of 9 °C on a shipment with limits of 2 to 8 °C is highlighted.
- [ ] When the readings stop, the device shows as Offline 4 minutes after the last reading, give or take the next 30-second refresh.

## Open questions

None currently.
