# P012 — Language and accessibility

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answer that the dashboard is English only. 

## Decision

The dashboard is in English only, and it's built to WCAG 2.2 AA so that it can be used with a keyboard, a screen reader and zoom.

## Business rules

1. Everything is in English. There's no Arabic, no right-to-left layout, and no language switch.
2. The one exception is truck plates, which are shown in Arabic, as on the truck, and keep their letter order inside the English layout (P005, T006).
3. We aim for WCAG 2.2 AA.
4. Everything works with just a keyboard, and the focused item always has a clear outline.
5. The dashboard works on desktops and laptops down to 1024 px wide, and at 200% zoom.
6. Dates are shown like "10 Dec 2026", times in 24-hour Cairo time, and units as °C, km and EGP.

## Acceptance criteria

- [ ] Every page is in English, and there's no language switch anywhere.
- [ ] You can sign in, add a truck, create a shipment and sign out with only the keyboard, and you can always see where the focus is.
- [ ] At 1024 px wide and at 200% zoom, nothing is cut off and no page scrolls sideways (wide tables may scroll inside their own box).
- [ ] Text and its background meet the AA contrast ratio (4.5 to 1 for normal text).
- [ ] A plate such as "ط ٣٤٥" shows in that order in the trucks list and on a shipment.

## Open questions

None currently.
