# @lasso/ui

Author: Mehzabeen Malik

React components for the McKesson.com Design System 2026, built on
[`@lasso/design-tokens`](../design-tokens/README.md). Each one matches a Figma component set in
**Client-McKesson.com-Design-System-2026**, including every variant and state.

## Setup

```css
/* src/index.css */
@import "tailwindcss";
@import "@lasso/ui/styles.css"; /* the design tokens + Tailwind scanning of this package */
```

`styles.css` imports the tokens itself, so an app needs only this one line. `web-customer` and
`web-internal` both have it.

## Button

Figma Buttons page, component set `Button`.

```tsx
import { Button, ButtonAnchor, ButtonLink } from "@lasso/ui";

<Button onClick={save}>Save</Button>                                  // primary
<Button variant="secondary" chevron="left" onClick={back}>Back</Button>
<Button variant="tertiary">Edit</Button>                              // the 32px button
<Button type="submit" disabled={!valid}>Continue</Button>

<ButtonLink to="/onboarding" chevron="right">Get started</ButtonLink> // router link
<ButtonAnchor href="https://www.mckesson.com">McKesson.com</ButtonAnchor>
```

| Prop       | Values                                       | Figma property |
| ---------- | -------------------------------------------- | -------------- |
| `variant`  | `primary` (default), `secondary`, `tertiary` | Type           |
| `chevron`  | `left`, `right`                              | Icon           |
| `disabled` | boolean                                      | State=Disable  |

- **Primary** and **Tertiary**: light-blue fill, navy label. Tertiary is 32px high, the others 44px.
- **Secondary**: white fill, link-blue outline and label.
- Hover and active: navy fill, white label, every type.
- Focus (keyboard only): a 1px ring 6px out, navy for Primary and Tertiary, link blue for Secondary.
- `Button` defaults to `type="button"`. Pass `type="submit"` in forms.
- Use `ButtonLink` / `ButtonAnchor` when the click goes somewhere and `Button` when it does
  something. A disabled link renders without an href, ignores clicks and is announced as a disabled
  link.

## Link

Figma Links page, component set `Link`.

```tsx
import { TextAnchor, TextLink } from "@lasso/ui";

<TextLink to="/help">Get help</TextLink>                              // router link, primary
<TextLink to="/" chevron="left">Back to McKesson.com Home</TextLink>
<TextAnchor href="mailto:support@example.com" variant="secondary">Email support</TextAnchor>
```

| Prop       | Values                                          | Figma property |
| ---------- | ----------------------------------------------- | -------------- |
| `variant`  | `primary` (16/24, default), `secondary` (14/24) | Type           |
| `chevron`  | `left`, `right`                                 | Icon           |
| `disabled` | boolean                                         | State=Disable  |

Link blue, Medium weight. Underlined on hover and active, navy-20 when disabled, and a 1px link-blue
focus ring.

### Sign-in additions

From the sign-in designs (Figma **CR - UI Sign In - Create Account**):

- `variant="inline"`: a link inside a sentence. It takes the surrounding text style and is always
  underlined ("contact IT Support", the legal line).
- `underline`: always underlined (the unauthenticated footer links).
- External `https:`, `http:` and `mailto:` links open in a new tab and say so to screen readers
  (`newTab`, `newTabLabel` to override).
- A `TextAnchor` without an `href` (a URL not configured yet) renders its text as plain text.
- `Button` / `ButtonAnchor`: `fullWidth`; `aria-disabled="true"` gets the disabled look but stays
  focusable (a busy form keeps focus on its button); `ButtonAnchor`'s `unavailableHint` shows an
  unconfigured destination as unavailable with a note.

## Sign-in components

Built from **CR - UI Sign In - Create Account**. Values come from the field, alert, ring and
unauthenticated-layout tokens in `@lasso/design-tokens`. No app copy, links or images live here:
they are props.

| Component                    | Figma           | Notes                                                                  |
| ---------------------------- | --------------- | ---------------------------------------------------------------------- |
| `UnauthLayout`               | 1:2059          | Logo header, photo panel, centred card, footer slot, optional glow     |
| `UnauthFooter`               | 1:2096 / 1:1739 | With `notice`: notice, then copyright and links; without: links spread |
| `LegalText`                  | 1:2090          | 14/24 legal text; put inline `TextAnchor`s in it                       |
| `Heading`, `Intro`           | H4, M Regular   | `Heading` takes focus when a screen opens                              |
| `TextField`, `PasswordField` | 1:49, 1:1709    | 44px outlined, floating label, error state; password has an eye toggle |
| `CodeInput`                  | 1:943, 1:982    | Six 56x72 digit boxes, paste and autofill, red when `invalid`          |
| `Alert`                      | 1:982           | Error banner, optional `title`; announced                              |
| `StatusMessage`, `Divider`   | 1:2087          | Polite status text; 0.5px rule                                         |
| `TextButton`                 | Link look       | A `<button>` styled as a secondary link, optional `chevron`            |
| `ProgressRing`               | 1:1650, 1:2103  | Turning ring, any size, optional centre content                        |
| `WorkspaceLoading`           | 1:2102          | "Setting up your workspace…" card on the grey backdrop                 |

```tsx
<TextField id="email" label="Email address" errorText={error} errorPlacement="overlay" />
<PasswordField id="password" label="Password" showLabel="Show password" hideLabel="Hide password" />
<Alert title="That code isn't right">Check the most recent email and try again.</Alert>
```

`TextField` error text takes space under the field by default; `errorPlacement="overlay"` puts it
in the gap below instead, which needs at least 24px under the field.

Icons (`CircleExclamationIcon`, `EyeIcon`, `EyeSlashIcon`, `CapsulesIcon`) are single glyphs from
McKesson's Font Awesome Pro font, inline as SVG and filled with `currentColor`; the font is not
shipped.

## Names

`TextLink` and `ButtonLink` are TanStack Router links (`to`, `params`, `search`, typed against the
app's routes), made with `createLink`. `TextAnchor` and `ButtonAnchor` are plain `<a href>` for
external URLs, `mailto:` and `tel:`. The names avoid clashing with TanStack's own `Link`.

For an element none of these fit, `buttonClassName({ variant })` and `textLinkClassName({ variant })`
return the classes.

## Tests

`pnpm --filter @lasso/ui test` covers rendering, variants, chevrons, disabled behavior, router
navigation and the code boxes, and compiles every class the components use against the tokens
(including a render of every component in each state), so a mistyped class fails the build instead
of shipping an unstyled control.
