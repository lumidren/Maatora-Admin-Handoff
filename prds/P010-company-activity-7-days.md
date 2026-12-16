# P010 — Company activity, last 7 days

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answers.

## Decision

Each company's tab shows four stats about its last 7 days, as cards and a bar chart with one bar per day.

## Business rules

1. The four stats are:
   - **Shipments by status:** the company's shipments whose planned start is in the 7 days, counted for each of the five statuses. A Draft with no planned start isn't counted.
   - **Readings outside the limits:** readings taken during the company's In Progress shipments that were outside that shipment's temperature limits.
   - **Trucks that sent data:** how many of the company's trucks sent at least one reading.
   - **Devices online or offline:** how many of the company's installed devices are online and offline right now, when the tab is opened or refreshed. This is the only stat that isn't counted over the 7 days. A device is online if it sent a reading in the last 4 minutes, the same rule as the live view (P011); otherwise it's offline. (Added 13 Dec 2026 while planning the 7-day stats task.)
2. "Last 7 days" means the last 7 calendar days including today, in Cairo time, and the dates are shown on screen.
3. The bar chart shows the shipments for each of the 7 days, by planned start, with each bar split by status.
4. The stats load when you open the tab, and after that only change when you press Refresh.
5. It's always 7 days. Door openings and stops aren't counted.
6. If nothing happened, you see zeros and "No activity in the last 7 days".

## Acceptance criteria

- [ ] On 11 Dec the section reads "5 Dec to 11 Dec 2026", with four cards and a chart.
- [ ] When a shipment planned to start on 9 Dec is added, nothing changes until you press Refresh, even after you switch to another window and come back. After Refresh, the 9 Dec bar grows by one, in its status's colour.
- [ ] A reading of 9 °C during an In Progress shipment with limits of 2 to 8 °C adds one to "Readings outside the limits".
- [ ] Company B's data never changes Company A's stats.

## Open questions

None currently.
