# Design system: screens before sign-in

Author: Mehzabeen Malik

Shared building blocks for the unauthenticated screens in `web-customer`:
sign-in, activation and password recovery. The source design is the Figma
file "CR - UI Sign In - Create Account" (login screen: node 1:2059).

Change a component or a token here and every screen that uses it follows.
Screens should not restyle these components with their own colours, sizes
or fonts. If a screen needs something new, add a variant here.

## Tokens (`src/styles/globals.css`)

**Palette.** Named as in Figma: `navy-100`, `navy-80`, `navy-20`, `blue-10`,
`light-blue-40`, `link-blue-100`, `gray-80`, `light-gray-100`,
`error-red-100`, `error-red-10`, `off-white-10`, plus `overlay` (the grey
behind the workspace-loading card). Tailwind makes utilities from them, for
example `text-navy-80` and `bg-blue-10`. Each points at the matching
`--color-mck-*` swatch in `@lasso/design-tokens` (`packages/js/design-tokens`),
so the shared palette is the source of the values.

**Semantic aliases.** Components use these, so a role can be pointed at a
different palette colour in one place:

| Alias        | Palette colour   | Use               |
| ------------ | ---------------- | ----------------- |
| `signin-bg`  | `blue-10`        | page background   |
| `signin-cta` | `light-blue-40`  | primary button    |
| `text-legal` | `light-gray-100` | legal and notices |
| `error-red`  | `error-red-100`  | field error       |
| `divider`    | `navy-20`        | card dividers     |
| `primary`    | `link-blue-100`  | links, focus ring |
| `slate`      | `navy-100`       | headings, body    |

**Text styles.** One utility per Figma text style. All but `type-label-m` come
from `@lasso/design-tokens` (`type-h4` is 22px on mobile there):

| Utility        | Figma style          | Size      |
| -------------- | -------------------- | --------- |
| `type-h4`      | Desktop/H4           | 24/32 500 |
| `type-body-l`  | Shared Styles/L      | 16/24 400 |
| `type-body-m`  | Shared Styles/M      | 14/24 400 |
| `type-label-m` | Shared Styles/M Med. | 14/24 500 |
| `type-body-s`  | Shared Styles/S      | 12/16 400 |

**Radii.** `rounded-input` (8px fields), `rounded-button` (pill),
`rounded-panel` (32px card), `rounded-tr-hero` (160px photo corner).

## Components (`import { … } from "../design-system"`)

| Component                    | Figma                      | Notes                                                                              |
| ---------------------------- | -------------------------- | ---------------------------------------------------------------------------------- |
| `UnauthLayout`               | 1:2059 page                | Header, photo panel, card, footer. `footer`, `glow`, `showLegalLine` props         |
| `UnauthHeader`               | Header 1:2061              | Logo                                                                               |
| `UnauthFooter`               | 1:2096 / 1:1739            | `variant="notice"` (sign-in) or `"links"`                                          |
| `LegalLine`                  | 1:2090                     | Terms of Use and Privacy Notice                                                    |
| `Heading`, `Intro`           | H4, M Regular              | `Heading` takes focus when a screen opens                                          |
| `TextField`, `PasswordField` | Forms / Inline Fields 1:49 | 44px, floating label, error state (1:1709); password has the eye toggle            |
| `Button`, `ButtonLink`       | Button 1:84                | `primary` (Light Blue fill) or `secondary` (Link Blue outline and text), 44px pill |
| `TextLink`                   | Link 1:88                  | `variant="inline" \| "standalone" \| "action"`; `to` for routes, `href` for URLs   |
| `TextButton`                 | Link look                  | For actions, not navigation; `arrow` adds the right arrow ("Resend")               |
| `CodeInput`                  | 1:943 / 1:982              | Six 56x72 digit boxes; red outline when `invalid`                                  |
| `ProgressRing`               | 1:1650 / 1:2103            | Turning ring, any size, optional icon in the middle                                |
| `WorkspaceLoading`           | 1:2102                     | "Setting up your workspace…" card on the grey backdrop                             |
| `Alert`                      | alert 1:982                | Error banner: optional `title`, then the text; announced                           |
| `StatusMessage`              | —                          | Neutral update, announced politely                                                 |
| `Divider`                    | 1:2087                     | 0.5px, Navy · 20                                                                   |

## Rules the components enforce

- External links open in a new tab and say so to screen readers.
- A URL that hasn't been configured yet (TBC) renders as text, not a dead link.
- Fields keep the same size in every state, so nothing jumps on focus.
  Error text takes space under the field by default; `errorPlacement="overlay"`
  (the sign-in screen) puts it in the gap below instead, which needs at least
  24px of space under the field.
- Icons from Font Awesome Pro (McKesson's brand fonts) are single SVGs in
  `public/images/icon-*.svg`, drawn at the design size; the font itself is
  not shipped.
- Copy lives in `src/content/signinCopy.ts`, not in these components.
