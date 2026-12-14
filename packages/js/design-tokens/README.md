# @mckesson/design-tokens

Author: Mehzabeen Malik

The foundations of the McKesson.com Design System 2026 as Tailwind CSS v4 tokens: color, typography,
grid, radius, the Button and Link component values, and the McKesson logo.

Source of truth: Figma file **Client-McKesson.com-Design-System-2026** (`KftP7ec9fzT1wx4P0B12Vh`),
pages Typography, Colors, Grid, Buttons, Links and Logo. Values were read from the file's local paint
styles, text styles, variables, layout grids and component sets, not from screenshots.

## Use

Apps get the tokens through [`@mckesson/ui`](../ui/README.md), whose `styles.css` imports them; that
is how `web-customer` and `web-internal` load them. To use the tokens without the components:

```css
/* src/index.css */
@import "tailwindcss";
@import "@mckesson/design-tokens/tokens.css";
@import "./styles/globals.css"; /* the app's older tokens, if any */
```

```tsx
import logoUrl from "@mckesson/design-tokens/logo/full-color.svg";
import logoWhiteUrl from "@mckesson/design-tokens/logo/white.svg";
```

The logo imports need `@mckesson/design-tokens` as a direct dependency of the app.

## Layers

| Layer      | Where                      | Example class / variable                       | Use it for                        |
| ---------- | -------------------------- | ---------------------------------------------- | --------------------------------- |
| Primitives | `@theme static`            | `bg-mck-navy-100`, `--color-mck-blue-40`       | Rarely; prefer a semantic token   |
| Semantic   | `@theme`                   | `text-content-link`, `bg-surface-subtle`       | Everyday UI color                 |
| Type       | `@theme` + `@utility`      | `type-h1`, `type-body-m`, `type-eyebrow-s`     | All text                          |
| Layout     | `@theme`, `:root`, utility | `page-container`, `page-grid`, `max-w-content` | Page column and grid              |
| Components | `:root`                    | `--button-primary-bg`, `--link-fg`             | Button and Link components (next) |

Primitives carry an `mck-` prefix because Figma's step names collide with Tailwind's default
palette: Figma's `Gray · 100` is `#333333`, Tailwind's `gray-100` is a near-white, and the apps still
use Tailwind's grays. Tailwind's default palette and its `text-xs` … `text-4xl` scale are unchanged.

## Color

Steps run 100 (darkest) to 10 (lightest), as in Figma. ★ marks Figma's "core" swatches.

| Family        | 100         | 80        | 60        | 40          | 20          | 10          |
| ------------- | ----------- | --------- | --------- | ----------- | ----------- | ----------- |
| navy          | ★ `#143359` | #365D7D   | #68859D   | #829AAE     | #CDD6DE     | #E6EBEF     |
| mckesson-blue | ★ `#005A8C` | #337BA3   | #669CBA   | #99BDD1     | #CCDEE8     | #E5EFF3     |
| blue          | ★ `#007BC7` | #3395D2   | #5BAFE1   | ★ `#B6E2FA` | #CFEBFA     | #E8F4FA     |
| teal          | ★ `#106E74` | ★ #007A6C | ★ #00997B | #6AC3AB     | #D4EDDA     | #F1F9F3     |
| orange        | ★ `#EF8200` | #F29B33   | #F5B466   | ★ `#FFD5A4` | #FCE6CC     | #FDF3E5     |
| red           | `#DA291C`   | #E15449   | #E97F77   | #F0A9A4     | #F8D4D2     | #FBEAE8     |
| gray          | ★ `#333333` | ★ #4E4E4E | #7E7F80   | #A4A6A7     | #C9CCCD     | ★ `#EFF2F4` |
| neutral       | ★ `#DEDBD1` | #E5E2DA   | #EBE9E2   | #F2F0EC     | ★ `#F5F4F1` | #F8F8F5     |

Singles: `mck-off-blue` ★ #ECF5F8, `mck-white` ★ #FFFFFF, `mck-black` ★ #1E1E1E.
Gradients: `bg-gradient-navy` (#005C90 → #04345C) and `bg-gradient-tan` (#F6F6F6 → #DFDBD0).

Figma's names for the special swatches: blue-100 is Link Blue, blue-40 Light Blue, teal-100 Dark
Teal, orange-40 Light Orange, red-100 Error Red, gray-80 Light Gray, gray-10 Off-white,
neutral-100 Tan, neutral-20 Bone, mckesson-blue-100 Logo Blue.

Semantic roles:

| Token                      | Primitive         | Role                      |
| -------------------------- | ----------------- | ------------------------- |
| `content-default`          | gray-100          | Body copy                 |
| `content-muted`            | gray-80           | Supporting copy           |
| `content-brand`            | navy-100          | Navy text (button labels) |
| `content-link`             | blue-100          | Links, interactive text   |
| `content-disabled`         | navy-20           | Disabled text             |
| `content-inverse`          | white             | Text on dark surfaces     |
| `content-error`            | red-100           | Error text                |
| `surface-default`          | white             | Cards, page body          |
| `surface-subtle`           | off-blue          | Tinted sections           |
| `surface-brand`            | mckesson-blue-100 | Logo-blue bands           |
| `surface-inverse`          | navy-100          | Dark surfaces             |
| `surface-disabled`         | navy-20           | Disabled fills            |
| `border-default`           | navy-20           | Dividers, outlines        |
| `border-interactive`       | blue-100          | Outlined controls         |
| `border-error`             | red-100           | Field error               |
| `status-error` / `-subtle` | red-100 / red-10  | Error banners             |

## Typography

Libre Franklin (loaded from Google Fonts in each app's `index.html`, weights 400/500/600/700).

| Utility          | Mobile (< 1024px)                  | Desktop (≥ 1024px) | Weight  |
| ---------------- | ---------------------------------- | ------------------ | ------- |
| `type-h1`        | 40 / 48                            | 56 / 64            | Medium  |
| `type-h2`        | 32 / 44                            | 44 / 56            | Medium  |
| `type-h3`        | 28 / 36                            | 32 / 44            | Medium  |
| `type-h4`        | 22 / 32                            | 24 / 32            | Medium  |
| `type-h5`        | 20 / 28                            | 20 / 28            | Medium  |
| `type-body-xl`   | 18 / 24                            |                    | Regular |
| `type-body-l`    | 16 / 24                            |                    | Regular |
| `type-body-m`    | 14 / 24                            |                    | Regular |
| `type-body-s`    | 12 / 16                            |                    | Regular |
| `type-eyebrow-m` | 14 / 24, 2.4px tracking, uppercase |                    | Medium  |
| `type-eyebrow-s` | 12 / 16, 1.5px tracking, uppercase |                    | Medium  |

Body styles come in Regular, Medium and Semibold in Figma: add `font-medium` or `font-semibold`.
For a fixed size use the underlying `text-heading-1` / `text-heading-1-mobile` / `text-body-m` etc.

## Grid and spacing

- Desktop: 12 columns, 80px columns, 24px gutters, centered: 1224px content (`max-w-content`).
- Mobile: 4 columns, 24px gutters, 25px side margins.
- `page-container` centers a column at the content width with the side margins; `page-grid` is the
  4-column grid that becomes 12 columns at `lg`.

Figma's Spacing variables are an 8px scale. Tailwind's default 4px scale already covers every step,
so no spacing tokens are added; use the Tailwind class:

| Figma | px  | Tailwind | Figma | px  | Tailwind |
| ----- | --- | -------- | ----- | --- | -------- |
| ¼     | 2   | `0.5`    | 5     | 40  | `10`     |
| ½     | 4   | `1`      | 6     | 48  | `12`     |
| 1     | 8   | `2`      | 7     | 56  | `14`     |
| 1,25  | 10  | `2.5`    | 8     | 64  | `16`     |
| 1,5   | 12  | `3`      | 8,5   | 68  | `17`     |
| 2     | 16  | `4`      | 9     | 72  | `18`     |
| 2,5   | 20  | `5`      | 10    | 80  | `20`     |
| 3     | 24  | `6`      | 15    | 120 | `30`     |
| 4     | 32  | `8`      | 20    | 160 | `40`     |
|       |     |          | 30    | 240 | `60`     |

## Buttons and links

The values from the Figma component sets, as `--button-*` and `--link-*` custom properties, used by
`@mckesson/ui`'s `Button` and `TextLink`.

- **Button**, all types: Shared Styles/M Medium (14/24), pill radius, 4px icon gap, 16px icon.
  Primary and Secondary are 44px high (8 / 16 padding), Tertiary 32px (4 / 12).
  - Primary and Tertiary: light blue (blue-40) fill, navy label.
  - Secondary: white fill, 1px link-blue border and label.
  - Hover and active, every type: navy fill, white label.
  - Disabled: navy-20 fill with a white label (Primary, Tertiary); navy-20 border and label (Secondary).
  - Focus: a 1px ring 6px outside the button, navy (Primary, Tertiary) or link blue (Secondary).
- **Link**: link-blue text; Primary uses L Medium (16/24), Secondary M Medium (14/24). Underline on
  hover and active, navy-20 when disabled, and a 1px link-blue focus ring with a 4px radius, 6px out.

## Form components and alerts

From the Input Form Field, Radio Button and Alerts pages, as plain custom properties used by
`@mckesson/ui`'s TextField, CodeInput, RadioCard and Alert:

- `--field-*`: the outlined 44px field (8px radius). Border gray-60, gray-100 on hover, 1.5px
  McKesson Blue while typing, 1.5px red-100 for errors, navy-20 when disabled. Label and
  supporting text navy-80 (navy-100 while typing); valid check navy-80, success check teal-60.
- `--requirement-*`: checklists under a field: Navy · 100 title and bullet, Navy · 80 text, and a teal
  check (the field's success check, not in Figma) for a met item.
- `--field-mask-*`: a hidden password's bullets (Medium 24/32, 4px apart).
- `--field-focus-ring*`: the Focus variants' ring: 2px navy-100, 2px out (radio cards).
- `--code-box-*`: the 56x72 digit boxes (navy-100 digits, gray-40 border when disabled).
- `--radio-card-*`, `--radio-*`, `--tag-*`: the choice card (12px radius; gray-60 border, 2px on
  hover with an off-blue fill, 2px link blue when selected), its 16px radio with a 10px link-blue
  dot, and the gray-10 "Recommended" tag.
- `--alert-*`: the four alert types, each a 10-step panel with a 100-step icon: info (blue-10,
  McKesson Blue icon), warning (orange-10, orange-100), error (red-10, red-100) and success
  (teal-10, teal-60).
- `--scrim` (`--modal-scrim`, `--drawer-scrim`): what sits behind a modal or a drawer, Navy at
  40%, so the page stays visible, dimmed (Figma **UI – Dashboard**, 2237:37291).
- `--overlay-bg`: solid gray-40 behind the full-page workspace-loading card, which has no page
  behind it (Figma **UI - Sign In and Create Account**).
- `--modal-*`: the modal card (white, 608px, 32px corners, 48/64 padding, 24px between groups,
  Navy · 100 title, Navy · 80 text).

## Sign-in components

From the sign-in file (Figma **CR - UI Sign In - Create Account**), used by `@mckesson/ui`'s sign-in
components:

- `--ring-*`: the progress ring (blue-10 track, link-blue arc).
- `--unauth-*`: the unauthenticated layout (blue-10 page, 32px card, 160px photo corner, navy-20
  divider, gray-80 legal text, blue-10 logo header). The card and the footer share one 577px column
  (`--unauth-column-width`: Figma's 8-column nested grid beside the photo, inset 120px each side),
  and the card has 68/72px padding.
- `--app-*`, `--avatar-*`, `--account-*`: signed-in pages (2533:3995): blue-10 page, white header,
  Navy · 100 avatar with off-blue initials, Navy · 100 name and a 75% Gray · 80 second line, and the
  notifications button (`--app-header-bell-*`: white with 16% light blue, Link Blue bell).
  The account menu (`--app-menu-*`, not in Figma): a white card with an 8px radius and a soft shadow,
  Navy · 100 items on off-blue when hovered or focused.
- `--status-card-*`: the message card on those pages, the same values as `--modal-*`.
- `--legal-*`: the legal page template (2535:4230): white page, 607px text column, Navy · 100 text
  and links, 5px between paragraphs, 24px between sections, an 1800px frame for an embedded form
  (`--legal-embed-height`), and Navy · 20 rules for tables (`--legal-table-border`).

## Open questions for design

- The Typography variables (Regular, Medium, Semibold, Bold) are all `0` in Figma. Weights here
  come from the text styles instead (400, 500, 600).
- The Neutral row is labelled differently on the canvas and in the styles: the canvas says
  "Bone • 100" and "Beige 20", the styles say "Bone • 20" and "Beige 10". The styles are used here.
- The Mobile Grid margin is 25px, not 24px like the gutter. It is used as drawn.
- No tablet grid. The grid and headings switch to desktop at 1024px.
- No success or warning colors yet.
- The 1px focus ring is thinner than the 2px WCAG 2.2 suggests for focus appearance (2.4.13, AAA).
- Fields have two focus variants, "Focus" (a navy ring) and "Active-Focus" (a McKesson Blue
  border). Browsers treat every focused text box as keyboard focus, so the fields and code boxes
  use Active-Focus only; the radio cards use the ring.
- Inline Fields shows a check in its Filled and Focus states without saying when it should appear.
  Here it appears only when the app sets `status="valid"`; `status="success"` gives the teal one.
- The radio's outline is 0.5px in Figma. It is kept, but browsers draw it as at least one device
  pixel.
