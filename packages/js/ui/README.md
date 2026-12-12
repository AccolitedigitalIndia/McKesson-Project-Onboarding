# @mckesson/ui

Author: Mehzabeen Malik

React components for the McKesson.com Design System 2026, built on
[`@mckesson/design-tokens`](../design-tokens/README.md). Each one matches a Figma component set in
**Client-McKesson.com-Design-System-2026**, including every variant and state.

## Setup

```css
/* src/index.css */
@import "tailwindcss";
@import "@mckesson/ui/styles.css"; /* the design tokens + Tailwind scanning of this package */
```

`styles.css` imports the tokens itself, so an app needs only this one line. `web-customer` and
`web-internal` both have it.

## See them

Run `pnpm dev` and open http://localhost:5173/dev/design-system for every token and component in
each state, with no sign-in. The page exists in development builds only
(`apps/web-customer/src/components/dev/DesignSystemGallery.tsx`). The app loads `@mckesson/ui` from
`dist`, so run `pnpm --filter @mckesson/ui build` after changing a component.

## Button

Figma Buttons page, component set `Button`.

```tsx
import { Button, ButtonAnchor, ButtonLink } from "@mckesson/ui";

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
import { TextAnchor, TextLink } from "@mckesson/ui";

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

## Form components and alerts

Built from the design system file's **Input Form Field**, **Radio Button** and **Alerts** pages.
Values come from the `--field-*`, `--code-box-*`, `--radio-card-*`, `--tag-*` and `--alert-*`
tokens in `@mckesson/design-tokens`.

| Component                     | Figma               | Notes                                                                                       |
| ----------------------------- | ------------------- | ------------------------------------------------------------------------------------------- |
| `TextField`, `PasswordField`  | Inline Fields       | 44px, floating label, `helperText`, `errorText`, `status` (valid/success), disabled lock    |
| `CodeInput`                   | One Time Password   | Six 56x72 boxes, 24/32 digits, paste and autofill, `invalid`, `disabled`                    |
| `RadioCardGroup`, `RadioCard` | Radio Box Selection | Choice cards on native radios (arrow keys work): title, `tag`, description, error, disabled |
| `Alert`                       | Alerts              | `type`: `info`, `warning`, `error` (default), `success`; optional `title`                   |
| `RequirementList`             | 2526:3253           | A checklist under a field ("Password must include"): bullet, or a teal check once met       |

```tsx
<TextField id="first" label="First Name" helperText="Please provide your first name" />
<TextField id="email" label="Email address" errorText={error} errorPlacement="overlay" />
<PasswordField id="password" label="Password" showLabel="Show password" hideLabel="Hide password" />

<RadioCardGroup name="method" legend="How you'll sign in" value={method} onChange={setMethod}>
  <RadioCard value="passkey" title="Passkey" tag="Recommended" description="Use your face…" />
  <RadioCard value="password" title="Password" description="Create a password…" />
</RadioCardGroup>

<Alert type="warning" title="Your session ends soon">Save your work.</Alert>
```

- `TextField` states follow Figma: gray-60 border, gray-100 on hover, a 1.5px McKesson Blue border
  with navy label and helper text while typing, 1.5px red with the error icon, navy-20 with a lock
  when disabled. `status="valid"` adds a navy check, `status="success"` a teal one. Error text
  replaces the helper text and takes space under the field; `errorPlacement="overlay"` puts it in
  the gap below instead, which needs at least 24px under the field.
- `PasswordField`: a hidden password shows as Figma's bullets (2526:3353): `•` in Medium 24/32, 4px
  apart (`--field-mask-*`), asked for with `-webkit-text-security: disc` so browsers don't pick
  another mask character. Shown, it is ordinary field text.
- `RadioCard`: the radio's accessible name is the title; the tag and description describe it.
  Keyboard focus draws the 2px navy ring from Figma's Focus variant.
- `Alert`: error and warning are announced at once (`role="alert"`), info and success politely
  (`role="status"`).

## Modal

`Modal` is every modal in the apps (Figma **UI - Sign In and Create Account**, session expiry warning
2399:4878): a white 608px card with 32px corners on the solid Gray · 40 overlay, an H4 title and M
Regular description in Navy · 80, 24px between groups. Values come from the `--modal-*` and
`--overlay-bg` tokens.

```tsx
<Modal
  open={open}
  onClose={() => setOpen(false)}
  title="Your session is about to expire"
  description="For your security, you'll be signed out due to inactivity."
  initialFocusRef={stayRef}
>
  <Button fullWidth ref={stayRef}>
    Stay logged in
  </Button>
</Modal>
```

It is a native `<dialog>` opened with `showModal()`: the page behind is inert, focus stays inside
and returns when it closes. The parent owns `open`; Escape, and a click on the overlay when
`closeOnBackdropClick` is set, call `onClose`. `align="start"` left-aligns it for forms.

## Sign-in components

Built from **CR - UI Sign In - Create Account**. Values come from the ring and
unauthenticated-layout tokens in `@mckesson/design-tokens`. No app copy, links or images live here:
they are props.

| Component                  | Figma          | Notes                                                                                                         |
| -------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------- |
| `UnauthLayout`             | 1:2059         | Logo header, photo panel, centred card, footer slot, optional glow                                            |
| `UnauthHeader`             | 1:2061         | The 72px blue-10 logo header (UnauthLayout and LegalPage use it)                                              |
| `UnauthFooter`             | 1:1739         | The one footer before sign-in: copyright, then the links spread; `to` for app pages, `href` for external ones |
| `LegalText`                | 1:2090         | 14/24 legal text; put inline `TextAnchor`s in it                                                              |
| `Heading`, `Intro`         | H4, M Regular  | `Heading` takes focus when a screen opens                                                                     |
| `StatusMessage`, `Divider` | 1:2087         | Polite status text; 0.5px rule                                                                                |
| `TextButton`               | Link look      | A `<button>` styled as a secondary link, optional `chevron`                                                   |
| `ProgressRing`             | 1:1650, 1:2103 | Turning ring, any size, optional centre content                                                               |
| `WorkspaceLoading`         | 1:2102         | "Setting up your workspace…" card on the grey backdrop                                                        |

## Status page

`StatusPage` is the page for a message to someone already signed in: no permission, a role still
being set up, a page they can't open, an unexpected error (Figma **UI - Sign In and Create
Account**, 2533:3995). `AppHeader` is its white 72px header, the header of every signed-in page
(2535:4111): the logo, and on the right the notifications button (`notifications`: a 44px
light-blue circle with a Link Blue bell) and the account (a Navy · 100 avatar with initials, the name
and a second line such as the practice). The
card, centred on the blue-10 page, is the modal's card: 608px, 48/64px padding, an H4 title, M
Regular text, then the actions 24px below, 10px apart. Values come from the `--app-*`,
`--avatar-*`, `--account-*` and `--status-card-*` tokens.

```tsx
<StatusPage
  logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
  account={{ initials: "DT", name: "Dr. Patel", detail: "Patel Ophthalmology" }}
  title="You don't have permission to access McKesson OnBoard"
  description="Contact IT Support to request access."
>
  <ButtonAnchor fullWidth href={itSupportUrl}>
    Contact IT Support
  </ButtonAnchor>
  <TextButton chevron="right" onClick={signOut}>
    Sign out
  </TextButton>
</StatusPage>
```

The title takes focus when the page opens. On small screens the header shows only the avatar; the
name stays for screen readers. With `accountMenu` (e.g. `[{ label: "Sign out", onSelect: signOut }]`),
the account becomes a button that opens a small menu (not in Figma: a white card with Navy · 100
items, `--app-menu-*`). It follows the WAI-ARIA menu button pattern: focus moves to the first item,
the arrow keys, Home and End move, Escape closes it and returns to the account, Tab closes it and moves
on from the account, and a click outside closes it. In the apps, use `SignedInStatusPage` (web-customer) or
`StaffStatusPage` (web-internal), which add the logo and the signed-in account. `/dev/status-page`
shows the page in development.

## Legal page

`LegalPage` is the page template for legal text: terms of use, privacy notices, consents (Figma
**UI - Sign In and Create Account**, 2535:4230). It has the logo header, an optional back link, then
a 607px column centred on white. The column holds the title (H4, the page's h1), the "last updated"
line (Eyebrow S) and `LegalSection`s. Each section is an M Bold heading (h2) over M Regular
paragraphs, 5px apart, with 24px between sections. Everything is Navy · 100, and links in the text
are underlined in the text colour. Values come from the `--legal-*` tokens.

```tsx
<LegalPage
  logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
  back={
    <TextLink to="/login" chevron="left">
      Back to sign in
    </TextLink>
  }
  title="Terms of Use"
  lastUpdated={{ label: "Last updated:", date: "May 12, 2023" }}
  footer={<UnauthFooter copyright="©2026 McKesson Corporation" links={links} />}
>
  <LegalSection heading="1.1. Introduction and Acceptance">
    <p>
      These Terms of Use govern <a href="https://www.mckesson.com/">www.mckesson.com</a>…
    </p>
    <p>
      <strong>Please read carefully.</strong>
    </p>
  </LegalSection>
</LegalPage>
```

Plain `<p>`, `<strong>`, `<a>`, `<ul>`, `<ol>` and tables inside a section are styled (tables, not in
Figma, ruled in Navy · 20 and scrolling sideways when wide), so text from a CMS
works as well as JSX. For text that arrives as HTML, pass it as `html`
(`<LegalSection heading={s.heading} html={s.html} />`): it is inserted as given, so pass only HTML
sanitised to an allow-list, as the BFF's `GET /legal/:slug` is.

For legal content that is a form rather than text, `<LegalEmbed src={url} title="Do Not Sell My
Information" />` shows the page in a sandboxed frame in the column, `--legal-embed-height` tall. The
site's Content-Security-Policy must allow the page's origin in `frame-src`.

In `web-customer`, `/legal/<slug>` shows the Terms of Use, Privacy Notice and Do Not Sell pages
(`LegalDocumentPage`), with the text (or, for Do Not Sell, the form to embed) from the BFF. `LegalPageLayout`
(`src/components/legal/LegalPageLayout.tsx`) adds the logo, "Back to sign in" and the common footer
for any other legal page. `/dev/legal-page` shows a whole page with sample text in development.

## Icons

Google **Material Symbols**, Outlined, weight 400, grade 0, fill 0, 24px optical size (Apache
2.0), the set the design system's Iconography and Alerts pages use. Each icon is the glyph's path,
inline as SVG and filled with `currentColor`; no icon font is shipped. Icons are decorative
(`aria-hidden`); `size` sets the width and height (default 24).

`CheckIcon`, `ErrorIcon`, `InfoIcon`, `WarningIcon`, `VerifiedIcon`, `LockIcon`, `NotificationsIcon`, `VisibilityIcon`,
`VisibilityOffIcon`, `PillIcon`, `ArrowBackIosNewIcon`, `ArrowForwardIosIcon`.

`Chevron` is not a Material icon: it draws the 16px arrow Figma's Button and Link components use
(`16/right arrow` and `16/left arrow`), a rounded 6×11 glyph set slightly low so it lines up with
the text. `up` and `down` turn it.

To add one, download its SVG from [fonts.google.com/icons](https://fonts.google.com/icons) with
those settings and add its path to `src/icons.tsx` with `materialIcon(name, d)`.

## Names

`TextLink` and `ButtonLink` are TanStack Router links (`to`, `params`, `search`, typed against the
app's routes), made with `createLink`. `TextAnchor` and `ButtonAnchor` are plain `<a href>` for
external URLs, `mailto:` and `tel:`. The names avoid clashing with TanStack's own `Link`.

For an element none of these fit, `buttonClassName({ variant })` and `textLinkClassName({ variant })`
return the classes.

## Tests

`pnpm --filter @mckesson/ui test` covers rendering, variants, chevrons, disabled behavior, router
navigation, the code boxes, fields, radio cards and alerts, and compiles every class the components use against the tokens
(including a render of every component in each state), so a mistyped class fails the build instead
of shipping an unstyled control.
