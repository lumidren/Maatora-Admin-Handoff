# T006 — UI: Tailwind v4, components, charts

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI).
## Decision

- **Styling:** Tailwind CSS `4.3.5` through @tailwindcss/vite `4.3.5`. Every colour, font, size, spacing, radius and shadow is a token in one `@theme` block (`engineering/design-system/tokens.md`).
- **Components:** shadcn/ui, added with the shadcn `4.23.1` command line tool. It copies each component's source into `frontend/src/components/ui/`, built on Radix UI primitives (radix-ui `1.8.1`).
- **shadcn helpers:** clsx `2.1.1`, tailwind-merge `3.7.1` and class-variance-authority `0.7.1` (the `cn()` helper and component variants that `shadcn init` sets up), and sonner `2.0.8` for toasts
- **Icons:** lucide-react `1.81.0`
- **Charts:** Recharts `3.11.1`, for the 7-day bar chart (`P010`)
- **Font:** Inter, self-hosted through @fontsource-variable/inter `5.3.0`

## Why

- **Tailwind v4 + shadcn/ui on Radix *(vs MUI / Ant Design / hand-made components)*:** The components are copied into our repo, so we own them and restyle them with our tokens. Radix handles keyboard use, focus and screen-reader roles for dialogs, menus, tabs and selects, which serves the accessibility recommendation in `P012`. Tailwind v4 keeps all tokens in one CSS block, matching our design-system tokens. MUI looks like Google's Material Design unless heavily restyled, and its own styling system competes with Tailwind tokens. Ant Design has a strong look of its own, a large bundle, and its tokens live in JavaScript. Hand-made components would need days to get keyboard and screen-reader behaviour right.
- **Recharts `3.11.1` *(vs Chart.js)*:** shadcn/ui's own chart parts are built on it, it draws SVG that we colour with our tokens, and a 7-bar chart needs nothing heavier. Chart.js draws to a canvas, which screen readers cannot read. SVG alone isn't enough either, so the numbers are also given as a table (see Consequences).
- **Self-hosted Inter *(vs Google Fonts)*:** No request to Google Fonts, so no admin's address is sent to a third party, and the dashboard works offline in the demo.
- **The four shadcn helpers:** every shadcn component imports `cn()` (clsx joins class names, tailwind-merge drops the clashing ones) and uses class-variance-authority for its variants, and the Toast part is built on sonner. Pinning them here lets `tasks/T001` run `shadcn init` once, so the later tasks can add components without being blocked (`/implement-task` refuses unlisted packages). Versions follow the same rule as the rest (newest stable at least two weeks old, checked 13 Dec 2026) and resolve with the other pins on Node `24.11.1` without warnings.
- **lucide-react *(vs mixed icon sets)*:** The icon set shadcn/ui uses, one consistent line style, and each icon is imported on its own so unused icons are not shipped.

## Consequences

- **Tokens only:** components never use raw colour or size values, only tokens (`engineering/design-system/usage.md`).
- **Component record:** each shadcn component we add is listed in `engineering/design-system/components.md` with what we changed.
- **One theme:** no dark mode in this release; the PRDs do not ask for it, and one theme halves the design work.
- **Chart for screen readers:** the 7-day chart (`P010`) has a visually hidden table beside it with the same numbers for each day, and the SVG itself is `aria-hidden`, so a screen reader reads the numbers once, as a table (`P012`).
- **Arabic plates:** truck plates are Arabic text inside the English, left-to-right layout (`P005`, `P012`). Every plate is rendered inside `<bdi dir="rtl" lang="ar">`, so its letters and digits keep their order in tables, dialogs and messages. Inter has no Arabic letters, so the font stack adds the system Arabic font as a fallback for plates only.
- **Pinning:** every version above is exact in `frontend/package.json` (`tdrs/T001`).
- **In code (added 15 Dec 2026, an example of the decision, no decision changed):**

  ```css
  /* frontend/src/styles/tokens.css (3 of the tokens shown; the full list is copied as is from engineering/design-system/tokens.md) */
  @import "tailwindcss";
  @import "@fontsource-variable/inter";   /* self-hosted Inter, no Google Fonts request */

  @theme {
    --color-foreground: #111111;          /* main text */
    --color-destructive: #C8200F;         /* status only: out of range, Fault, delete */
    --color-ring: #1F5EDB;                /* keyboard focus ring, the only blue */
  }
  ```

  ```tsx
  // A shadcn part, coloured only through tokens (no raw #hex or px: check:tokens fails the build)
  <Button variant="destructive">Cancel shipment</Button>

  // An Arabic plate inside the English layout (P005, P012)
  <bdi dir="rtl" lang="ar">{truck.plate}</bdi>

  // The 7-day chart (P010): the SVG is hidden from screen readers, the table is read instead (P012)
  <div aria-hidden="true">
    <ResponsiveContainer width="100%" aspect={3}>
      <BarChart data={days}>
        {/* one bar per day, split by shipment status (P010 rule 3); colours are tokens */}
        {statuses.map((s) => <Bar key={s} dataKey={s} stackId="day" fill={statusColour[s]} />)}
      </BarChart>
    </ResponsiveContainer>
  </div>
  <table className="sr-only">{/* the same number for each day */}</table>
  ```
