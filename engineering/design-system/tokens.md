# Tokens

**Status: Accepted** (13 Dec 2026, lumidren and Omar). by lumidren, 11 Dec 2026. Every design value is defined **once** here and copied as is into `frontend/src/styles/tokens.css`. Components use the token names, never the raw values ([usage.md](usage.md)).

The colour names follow shadcn/ui's naming (`background`, `foreground`, `primary`, `muted` …) so its components (T006) use our tokens with no changes.

```css
@import "tailwindcss";
@import "@fontsource-variable/inter";

@theme {
  /* Colour: surfaces and text */
  --color-background: #FFFFFF;          /* page and cards */
  --color-foreground: #111111;          /* main text */
  --color-muted: #F6F6F6;               /* grey blocks: table headers, stat cards, hover */
  --color-muted-foreground: #5E5E5E;    /* secondary text, captions, timestamps */
  --color-divider: #E8E8E8;             /* hairline rows and section lines (decorative) */
  --color-border: #8F8F8F;              /* input and control outlines */

  /* Colour: actions */
  --color-primary: #111111;             /* the one main action per screen */
  --color-primary-foreground: #FFFFFF;
  --color-secondary: #F6F6F6;           /* secondary buttons */
  --color-secondary-foreground: #111111;
  --color-ring: #1F5EDB;                /* keyboard focus ring, the only blue */

  /* Colour: status only */
  --color-success: #0E7A43;             /* in range, active, completed */
  --color-success-subtle: #E7F4EC;
  --color-warning: #8A5300;             /* offline, waiting, draft */
  --color-warning-subtle: #FFF4E0;
  --color-destructive: #C8200F;         /* out of range, Fault, delete, cancel */
  --color-destructive-subtle: #FDECEA;

  /* Colour: charts (black-to-grey; status colours only for status series) */
  --color-chart-1: #111111;
  --color-chart-2: #5E5E5E;
  --color-chart-3: #A6A6A6;

  /* Type */
  --font-sans: "Inter Variable", system-ui, "Segoe UI", Arial, sans-serif;
  --text-xs: 0.75rem;   --text-xs--line-height: 1rem;      /* 12 px: table meta */
  --text-sm: 0.875rem;  --text-sm--line-height: 1.25rem;   /* 14 px: body, tables, forms */
  --text-base: 1rem;    --text-base--line-height: 1.5rem;  /* 16 px: section text */
  --text-lg: 1.25rem;   --text-lg--line-height: 1.75rem;   /* 20 px: section titles */
  --text-xl: 1.5rem;    --text-xl--line-height: 2rem;      /* 24 px: page titles */
  --text-2xl: 2rem;     --text-2xl--line-height: 2.5rem;   /* 32 px: stat numbers */
  --font-weight-normal: 400;
  --font-weight-medium: 500;
  --font-weight-bold: 700;
  --tracking-tight: -0.01em;            /* headings only */

  /* Space: Tailwind's 4 px step (p-1 = 4 px, p-4 = 16 px, p-6 = 24 px) */
  --spacing: 0.25rem;

  /* Shape */
  --radius-sm: 6px;                     /* badges, small controls */
  --radius-md: 8px;                     /* buttons, inputs */
  --radius-lg: 12px;                    /* cards, dialogs */

  /* Depth: flat by default; shadow only for things that float */
  --shadow-overlay: 0 8px 24px rgb(0 0 0 / 0.12);   /* dialogs, menus, toasts */

  /* Motion */
  --ease-standard: cubic-bezier(0.2, 0, 0, 1);
  --duration-fast: 120ms;               /* hover, press */
  --duration-base: 200ms;               /* dialogs, toasts */

  /* Layout */
  --breakpoint-lg: 64rem;               /* 1024 px: the smallest supported width */
}

:root {
  --layout-sidebar: 15rem;              /* 240 px navigation */
  --layout-content-max: 90rem;          /* 1440 px */
  --layout-table-row: 2.75rem;          /* 44 px: dense but clickable */
}
/* Layout sizes live in :root, not @theme, because they are not a scale Tailwind should
   turn into utilities. Use them with the variable shorthand: w-(--layout-sidebar). */

@media (prefers-reduced-motion: reduce) {
  * { transition-duration: 0ms !important; animation-duration: 0ms !important; }
}
```

## Contrast check

Computed with the WCAG 2.2 formula on 11 Dec 2026. AA needs 4.5:1 for text and 3:1 for control outlines and focus rings.

| Pair | Ratio | Result |
| --- | --- | --- |
| foreground on background | 18.88:1 | Pass |
| foreground on muted | 17.47:1 | Pass |
| muted-foreground on background | 6.48:1 | Pass |
| muted-foreground on muted | 6.00:1 | Pass |
| primary-foreground on primary | 18.88:1 | Pass |
| success on success-subtle | 4.78:1 | Pass |
| warning on warning-subtle | 5.81:1 | Pass |
| destructive on destructive-subtle | 5.00:1 | Pass |
| white on destructive | 5.72:1 | Pass |
| border on background (control outline) | 3.23:1 | Pass |
| ring on background (focus) | 5.70:1 | Pass |

`divider` (#E8E8E8) is decorative only (row lines); it never carries meaning on its own.

## Why these values

- **Near-black #111111, not pure black:** slightly softer on white for long reading, still 18.88:1.
- **One accent colour, blue, only for the focus ring:** keyboard users must always see where they are (P012); using blue nowhere else keeps it unmistakable.
- **Status colours are dark enough for text** and come with a light "subtle" partner for badge backgrounds.
- **14 px body text:** admin tables need density (Ant-like density, Base-like clarity); 16 px is kept for paragraphs.
- **4 px spacing step and three radii:** few enough choices that every screen looks the same.
