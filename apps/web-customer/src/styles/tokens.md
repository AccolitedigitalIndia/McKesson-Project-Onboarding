# Design Tokens

> **Legacy.** The McKesson.com Design System 2026 foundations now live in
> [`@mckesson/design-tokens`](../../../../packages/js/design-tokens/README.md). This page documents the
> app's older tokens in `globals.css`, kept while screens move over. Write new code against the
> package.

**Source of truth:** `apps/web-customer/src/styles/globals.css` (`@theme {}` block).
**Figma source:** `McKesson-UI-Design` (`96MJl0mMhnoRyRWy7almG7`), node `608:4083` (Welcome Pre-Onboarding-0).

---

## How Tokens Become Tailwind Classes

Tailwind v4 auto-generates utility classes from every `--color-*`, `--radius-*`, and `--font-size-*` custom property declared in `@theme {}`.

| Token name               | Generated classes                            |
| ------------------------ | -------------------------------------------- |
| `--color-cta`            | `bg-cta`, `text-cta`, `border-cta`           |
| `--color-primary`        | `bg-primary`, `text-primary`                 |
| `--color-text-primary`   | `text-text-primary`                          |
| `--radius-card`          | `rounded-card`                               |
| `--radius-button`        | `rounded-button`                             |
| `--font-size-2xl`        | `text-2xl` (overrides Tailwind default)      |
| `--font-weight-semibold` | `font-semibold` (overrides Tailwind default) |

---

## Color Tokens

### Page & Canvas

| Token                     | Class                 | Hex       | When to use                                                                                     |
| ------------------------- | --------------------- | --------- | ----------------------------------------------------------------------------------------------- |
| `--color-page-bg`         | `bg-page-bg`          | `#f5f4f1` | Outermost page / `<body>` background                                                            |
| `--color-surface`         | `bg-surface`          | `#ffffff` | Card, modal, panel backgrounds                                                                  |
| `--color-surface-header`  | `bg-surface-header`   | `#ecf5f8` | Card header row (Corporate Lightest Blue)                                                       |
| `--color-surface-accent`  | `bg-surface-accent`   | `#d0e6f2` | Tinted accent rows (Corporate Light Blue)                                                       |
| `--color-border`          | `border-border`       | `#d0d6de` | Card outlines, row dividers (Grayscale/Border)                                                  |
| `--color-border-light`    | `border-border-light` | `#b6e2fa` | Light blue card borders — How It Works cards, section containers (Corporate Primary/Light Blue) |
| `--color-surface-neutral` | `bg-surface-neutral`  | `#f1f1f1` | Neutral gray — default/pending status badge background (Figma fill_TDYJEM)                      |

### Sidebar

| Token                       | Class                  | Value                    | When to use                     |
| --------------------------- | ---------------------- | ------------------------ | ------------------------------- |
| `--color-sidebar-from`      | _(gradient stop)_      | `#1d3257`                | Top of sidebar gradient         |
| `--color-sidebar-to`        | _(gradient stop)_      | `#005a8c`                | Bottom of sidebar gradient      |
| `--color-sidebar-text`      | `text-sidebar-text`    | `#ffffff`                | Active nav labels, stepper text |
| `--color-sidebar-muted`     | `text-sidebar-muted`   | `rgba(255,255,255,0.55)` | Inactive nav items              |
| `--color-sidebar-active-bg` | `bg-sidebar-active-bg` | `rgba(204,204,204,0.2)`  | Active nav item highlight       |

**Apply the sidebar gradient:** `className="bg-sidebar-gradient"` (defined as `@layer utilities` in globals.css).

### Brand & Interactive

| Token                    | Class                        | Hex       | When to use                                                                                                                                                      |
| ------------------------ | ---------------------------- | --------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--color-primary`        | `bg-primary`, `text-primary` | `#007bc7` | Cobalt blue — interactive links, focus rings, accents. **Warning:** `text-primary` = cobalt blue, NOT primary text color. For body text use `text-text-primary`. |
| `--color-primary-hover`  | `hover:bg-primary-hover`     | `#005a8c` | Hover state on primary-colored elements                                                                                                                          |
| `--color-primary-light`  | `bg-primary-light`           | `#ecf5f8` | Lightest Blue — card header tint, info chip backgrounds                                                                                                          |
| `--color-slate`          | `bg-slate`, `text-slate`     | `#143359` | Dark Slate Blue — heavy headings, dark backgrounds                                                                                                               |
| `--color-cta`            | `bg-cta`                     | `#ef8200` | McKesson Orange — primary CTA buttons (Confirm & Send)                                                                                                           |
| `--color-cta-hover`      | `hover:bg-cta-hover`         | `#c96d00` | CTA button hover state                                                                                                                                           |
| `--color-cta-text`       | `text-cta-text`              | `#ffffff` | Text/icon on orange CTA buttons                                                                                                                                  |
| `--color-cta-warm`       | `bg-cta-warm`                | `#ffc98a` | Warm peach CTA — used on dark `bg-sidebar-gradient` surfaces (Figma fill_9E90WA). Pair with `text-slate` and `focus-visible:ring-slate`.                         |
| `--color-cta-warm-hover` | `hover:bg-cta-warm-hover`    | `#d9ab75` | Hover state for warm peach CTA (~15% darker)                                                                                                                     |

### Teal Accents

| Token               | Class                  | Hex       | When to use                             |
| ------------------- | ---------------------- | --------- | --------------------------------------- |
| `--color-teal`      | `bg-teal`, `text-teal` | `#b2eae0` | AI Insight chip background, teal badges |
| `--color-teal-dark` | `text-teal-dark`       | `#2d9e8f` | Teal text on light surfaces             |

### State Colors

Success, Warning, and Error colors are not present in the Figma file's explicit palette. The values below are standard semantic colors chosen to match WCAG AA contrast against white backgrounds.

| Token                  | Class               | Hex       | When to use                             |
| ---------------------- | ------------------- | --------- | --------------------------------------- |
| `--color-success`      | `text-success`      | `#16a34a` | Verified status text / icon (green)     |
| `--color-success-bg`   | `bg-success-bg`     | `#dcfce7` | Success badge / banner background       |
| `--color-success-text` | `text-success-text` | `#14532d` | Text inside success backgrounds         |
| `--color-warning`      | `text-warning`      | `#d97706` | HIN-not-found warning, amber indicators |
| `--color-warning-bg`   | `bg-warning-bg`     | `#fef3c7` | Warning badge / banner background       |
| `--color-warning-text` | `text-warning-text` | `#78350f` | Text inside warning backgrounds         |
| `--color-error`        | `text-error`        | `#dc2626` | Error messages, failed validation       |
| `--color-error-bg`     | `bg-error-bg`       | `#fee2e2` | Error badge / banner background         |
| `--color-error-text`   | `text-error-text`   | `#7f1d1d` | Text inside error backgrounds           |

### Text Hierarchy

| Token                    | Class                 | Hex       | When to use                                                                                                                                                        |
| ------------------------ | --------------------- | --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `--color-text-primary`   | `text-text-primary`   | `#333333` | Body text, headings (Grayscale/Black)                                                                                                                              |
| `--color-text-secondary` | `text-text-secondary` | `#4a5565` | Labels, helper text, subtext                                                                                                                                       |
| `--color-text-hint`      | `text-text-hint`      | `#4b3a5a` | Figma "Grayscale/Hint_text" — guiding/descriptive body copy (e.g. welcome screen paragraphs). **Not for form placeholders** — use `text-text-secondary` for those. |
| `--color-text-disabled`  | `text-text-disabled`  | `#d0d6de` | Disabled inputs, unavailable actions                                                                                                                               |

---

## Typography

**Font family:** Libre Franklin — loaded via Google Fonts in `apps/web-customer/index.html`.
Weights loaded: 400, 500, 600, 700.

### Font Size Scale

Mapped from Figma named text styles:

| Token              | Class       | px  | Figma source              | Typical use                         |
| ------------------ | ----------- | --- | ------------------------- | ----------------------------------- |
| `--font-size-xs`   | `text-xs`   | 10  | Caps label style (XKRR5N) | ALL-CAPS metadata labels, tags      |
| `--font-size-sm`   | `text-sm`   | 14  | Body txt/Small, Button    | Form labels, helper text, nav items |
| `--font-size-base` | `text-base` | 16  | Body txt/Medium/Regular   | Body text, row values               |
| `--font-size-lg`   | `text-lg`   | 18  | style_30L4T0              | Sub-section headings                |
| `--font-size-xl`   | `text-xl`   | 20  | Interpolated              | Card headings, subheadings          |
| `--font-size-2xl`  | `text-2xl`  | 24  | Desktop Headlines/H4/Bold | Section headings                    |
| `--font-size-3xl`  | `text-3xl`  | 32  | Grayscale/Black heading   | Page-level headings                 |
| `--font-size-4xl`  | `text-4xl`  | 41  | Desktop Headlines/H2      | Hero / landing page titles          |

### Font Weights

> **Warning — built-in override:** These tokens replace Tailwind v4's default font-weight scale.
> `font-bold`, `font-medium`, `font-semibold`, and `font-normal` are now coupled to these token values.
> The current values match Tailwind defaults (400/500/600/700), so this is harmless today — but changing
> a token value changes every use of the corresponding class across the whole codebase, not just token-aware components.

| Token                    | Class           | Value | Typical use                             |
| ------------------------ | --------------- | ----- | --------------------------------------- |
| `--font-weight-normal`   | `font-normal`   | 400   | Body copy, captions                     |
| `--font-weight-medium`   | `font-medium`   | 500   | Nav labels, section labels, button text |
| `--font-weight-semibold` | `font-semibold` | 600   | Card headings, sub-section titles       |
| `--font-weight-bold`     | `font-bold`     | 700   | CTA button text, page titles            |

---

## Border Radius

Derived from Figma `borderRadius` values on the Welcome Pre-Onboarding-0 frame:

| Token             | Class            | Value | Used on                                       |
| ----------------- | ---------------- | ----- | --------------------------------------------- |
| `--radius-card`   | `rounded-card`   | 24px  | SectionCard, AppShell panels, main containers |
| `--radius-inner`  | `rounded-inner`  | 12px  | Inner section cards, nested panels            |
| `--radius-button` | `rounded-button` | 100px | CTA buttons (pill-shaped)                     |
| `--radius-badge`  | `rounded-badge`  | 100px | Status pills, archetype chips, tags           |
| `--radius-input`  | `rounded-input`  | 8px   | Form inputs, text areas (reasonable default)  |

---

## Spacing

Tailwind v4's default scale (4px base unit) covers all spacing values in this design:

| Figma measurement | Tailwind class |
| ----------------- | -------------- |
| 4px gap           | `gap-1`        |
| 8px gap / pad     | `gap-2`, `p-2` |
| 12px gap / pad    | `gap-3`, `p-3` |
| 16px gap          | `gap-4`        |
| 20px gap          | `gap-5`        |
| 24px pad          | `p-6`          |
| 28px pad (button) | `px-7`         |
| 32px gap          | `gap-8`        |

No custom spacing tokens are needed — do not add them without a confirmed off-grid Figma measurement.

---

## Gradient Utility

Apply the sidebar gradient with: `className="bg-sidebar-gradient"`

This is defined in `@layer utilities` in `globals.css` because `@theme` only accepts static CSS custom properties — not multi-line rules. The utility consumes `--color-sidebar-from` and `--color-sidebar-to`.

```css
.bg-sidebar-gradient {
  background: linear-gradient(135deg, var(--color-sidebar-from) 0%, var(--color-sidebar-to) 100%);
}
```

---

## Usage Rules

1. **No hex literals in JSX/TSX.** Always reference a Tailwind token class.
2. **No inline `style` props** for any value covered by a token (colors, spacing, typography, radii).
3. **Pick semantic names,** not the closest Tailwind built-in. Use `bg-cta` not `bg-orange-500`.
4. **Pair state tokens** for accessible contrast: use `bg-success-bg` with `text-success-text` (not `text-success`) for text inside colored banners.
5. **No `dark:` variants.** Dark mode is out of scope for PoC and will be removed in code review.
6. **No new tokens without a Figma source.** If a new color is needed, trace it to a Figma node before adding to globals.css.
