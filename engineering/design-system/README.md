# Design system: approach

**Status: Accepted** (13 Dec 2026, lumidren and Omar). by lumidren, 11 Dec 2026, updated 13 Dec 2026. Files: [tokens.md](tokens.md) (the values), [usage.md](usage.md) (the rules), [components.md](components.md) (the parts). Tools are fixed in T006.

## Four approaches compared

The deck asks for at least three named admin-dashboard approaches; we compared four, judged on density, readability, accessibility and effort (slide 15). Scores are 1 (poor) to 5 (best) for this dashboard and this team.

| Approach | Density | Readability | Accessibility | Effort for us | Notes |
| --- | --- | --- | --- | --- | --- |
| **Material Design 3** (Google; through MUI) | 3 | 4 | 4 | 3 | Roomy by default, built for touch; looks like a Google product unless heavily restyled, and its styling system fights Tailwind tokens. |
| **Ant Design** (Ant Group's enterprise design language) | 5 | 3 | 3 | 3 | Made for dense admin panels, rich tables. A busy look of its own, small grey text, tokens in JavaScript instead of one CSS file. |
| **Base** (Uber's design system; flat black and white) | 4 | 5 | 4 | 2 | Very clear: white surfaces, black actions, colour only for status. Its React library (Base Web) uses its own styling engine, not Tailwind, so we cannot use it directly. |
| **shadcn/ui** (Radix primitives + Tailwind) | 4 | 4 | 5 | 5 | Accessible primitives, source copied into our repo, styled entirely by Tailwind tokens. Its default look is plain, ready to restyle. |

## Choice

**shadcn/ui for the parts, with a flat black-and-white visual language in the spirit of Base.**

- **Parts from shadcn/ui:** it scores best on accessibility (Radix handles keyboard use, focus and screen-reader roles for dialogs, menus, selects and tabs) and on effort (the code lives in our repo and takes our tokens directly). This serves P012 and the nine-day deadline.
- **Look in the spirit of Base:** for a tool people stare at all day, the clearest choice is white surfaces, near-black text and actions, light grey blocks and hairline rows, and colour used **only** for status (green good, amber warning, red problem). Temperature warnings and devices in Fault then stand out because nothing else is coloured. It also matches the Maatora customer app's flat style, so the two products feel like one company.
- **Not copied:** no other company's name, logo or typeface. We use the open Inter font and our own tokens.

**What we deliberately avoid,** because it makes an interface look auto-generated and hurts trust with customers: glass effects, glows and coloured shadows, gradients, pulsing dots, tiny uppercase labels above every title, and everything in tinted cards.

## Decisions that follow

- One light theme, no dark mode (T006).
- English only, left to right (P012). The one exception is truck plates, which are Arabic text shown right to left inside the English layout (P005).
- Desktop and laptop first, still usable at 1024 px wide and 200% zoom (P012).
- Every colour pair meets WCAG 2.2 AA contrast; the ratios are listed in [tokens.md](tokens.md).
