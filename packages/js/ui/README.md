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

## Names

`TextLink` and `ButtonLink` are TanStack Router links (`to`, `params`, `search`, typed against the
app's routes), made with `createLink`. `TextAnchor` and `ButtonAnchor` are plain `<a href>` for
external URLs, `mailto:` and `tel:`. The names avoid clashing with TanStack's own `Link`.

For an element none of these fit, `buttonClassName({ variant })` and `textLinkClassName({ variant })`
return the classes.

## Tests

`pnpm --filter @lasso/ui test` covers rendering, variants, chevrons, disabled behavior, router
navigation, and compiles every class the components use against the tokens, so a mistyped class
fails the build instead of shipping an unstyled button.
