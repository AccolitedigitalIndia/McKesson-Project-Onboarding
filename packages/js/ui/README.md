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

| Component                     | Figma                 | Notes                                                                                                                                                 |
| ----------------------------- | --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TextField`, `PasswordField`  | Inline Fields         | 44px, floating label, `helperText`, `errorText`, `status` (valid/success), disabled lock                                                              |
| `TextArea`                    | (none yet)            | Multi-line field on the inline field's tokens and states, label on the border, min 120px, `helperText`, `errorText`; not in the DS file yet           |
| `CodeInput`                   | One Time Password     | Six 56x72 boxes, 24/32 digits, paste and autofill, `invalid`, `disabled`                                                                              |
| `RadioCardGroup`, `RadioCard` | Radio Box Selection   | Choice cards on native radios (arrow keys work): title, `tag`, description, error, disabled                                                           |
| `Alert`                       | Alerts (DS 7520:1969) | `type`: `info`, `warning`, `error` (default), `success`; optional `title`; `actions` gives the larger alert with a row of actions (Figma Button=True) |
| `RequirementList`             | 2526:3253             | A checklist under a field ("Password must include"): bullet, or a teal check once met                                                                 |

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
2399:4878): a white 608px card with 32px corners over the dimmed page (Navy at 40%), an H4 title and M
Regular description in Navy · 80, 24px between groups. Values come from the `--modal-*` and
`--modal-scrim` tokens.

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

## Work-queue components

The Command Center's My Queue (`apps/web-internal/src/features/queue`), from Figma **UI – Dashboard**
(`yi7A9L46xHOnDIuowEom5X`: My Queue 2237:36071, Filters 2237:37291 / 2237:38610, Notifications
2237:40668). Every value is a token in the Command Center block of `tokens.css` (`--pill-*`,
`--table-*`, `--hero-*`, `--drawer-*`, `--notice-*` …). The status icons, priority dots, hero circles
and glyphs are the Figma exports in `@mckesson/design-tokens/icons` (see its README), never redrawn.

| Component                                                                                                                                                                             | Figma                                                                                                                                                                                                                                                                                                                                  | What it is                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `StatusBadge`                                                                                                                                                                         | Status Badge (DS 7520:2148)                                                                                                                                                                                                                                                                                                            | On Track (teal, with or without a count) / At Risk / Overdue, the data states `needs_review`, `validated`, `captured`, `externally_sourced`, and `info`; `count` adds the white Number Badge.                                                                                                                                                                                                                                                                                     |
| `PriorityBadge`                                                                                                                                                                       | Priority Badge                                                                                                                                                                                                                                                                                                                         | The priority dots (high, medium, standard) and the amount.                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `CountTag`                                                                                                                                                                            | Number Badge (blue, DS 7580:1545)                                                                                                                                                                                                                                                                                                      | The count next to a tab, filter or section title: Blue · 5, a Light Blue · 40 hairline, Link Blue text; `urgent` for red. `NumberBadge` is the same badge in white (or `variant="blue"`).                                                                                                                                                                                                                                                                                         |
| `Tabs`                                                                                                                                                                                | Simple Tabs                                                                                                                                                                                                                                                                                                                            | Tabs with count tags; one tab stop, arrow keys, Home, End. Give the panel `id={panelId}` and `aria-labelledby={tabId(idPrefix, value)}`.                                                                                                                                                                                                                                                                                                                                          |
| `Button` `icon`                                                                                                                                                                       | Button                                                                                                                                                                                                                                                                                                                                 | A leading icon, e.g. `<Button variant="secondary" icon={FilterGlyph}>Filter By</Button>`.                                                                                                                                                                                                                                                                                                                                                                                         |
| `SearchField`                                                                                                                                                                         | Search (DS 7503:1520)                                                                                                                                                                                                                                                                                                                  | 44px search box with the 16/search glyph; a 1.5px Navy border while typing; `onClear` adds the Link Blue clear button once it has a value.                                                                                                                                                                                                                                                                                                                                        |
| `SegmentedControl`                                                                                                                                                                    | Filter/Tabs                                                                                                                                                                                                                                                                                                                            | Table / Cards, All / Unread: a white track, the selected item filled Link Blue; `tone="onDark"` on the hero.                                                                                                                                                                                                                                                                                                                                                                      |
| `DataTable`                                                                                                                                                                           | List                                                                                                                                                                                                                                                                                                                                   | Blue · 10 header with sort chevrons and info notes, 64px rows, expandable rows, a fixed-width last cell, `rowOverlay` for a call to action at the row's end ("Start Onboarding"): a cell it partly covers makes room so its text wraps beside the button. With `expansion.title` an open row turns Blue · 10 and shows a white toggle, the title and `expansion.action` in place of its cells. Columns with `collapse` drop out when space is short and reach `expansion.render`. |
| `SummaryPanel`, `SummaryCard`, `SummaryStack`, `SummaryPair`, `SummaryColumns`, `SummaryColumn`, `SummaryField`, `SummaryText`, `ProgressStat`, `SummaryBand`, `RingStat`, `ToneText` | Expanded row (2340:19822)                                                                                                                                                                                                                                                                                                              | What opens under a row: white cards of labelled fields on Blue · 10, and a white band of progress cards with a ring each. A size container, so it stacks when the table is narrow. `SummaryStack` with one `fill` card keeps both halves the same height.                                                                                                                                                                                                                         |
| `RecordCardGrid`, `RecordCard`                                                                                                                                                        | Cards (2253:8869)                                                                                                                                                                                                                                                                                                                      | The cards view of a queue: a 16px-corner card with a Blue · 10 heading (name, detail line, the arrow into the record) over its fields two to a row with a hairline between rows, and an optional footer for the record's own action. Three across, then two, then one as the space narrows.                                                                                                                                                                                       |
| `CellText`                                                                                                                                                                            | List                                                                                                                                                                                                                                                                                                                                   | Text of a table cell that is not the row's Navy: `muted`, `danger` (a late date) or `strong`, with an optional 16px icon in a warning or success colour.                                                                                                                                                                                                                                                                                                                          |
| `HeroTitle`, `HeroText`, `HeroCardSkeleton`                                                                                                                                           | Hero (2237:36072)                                                                                                                                                                                                                                                                                                                      | The welcome line, the sentence under it or the date, and a summary card that is loading.                                                                                                                                                                                                                                                                                                                                                                                          |
| `TabDescription`                                                                                                                                                                      | Simple Tabs                                                                                                                                                                                                                                                                                                                            | The sentence under the tabs that says what the open tab lists.                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `AppPage`, `PageGutter`                                                                                                                                                               | –                                                                                                                                                                                                                                                                                                                                      | The signed-in page (header at the top, content filling the rest) and a block between the page's side gutters.                                                                                                                                                                                                                                                                                                                                                                     |
| `AppPage` `fill`, `DetailLayout`, `AppHeader` `divider`                                                                                                                               | A page with a rail: `fill` makes the page the window's height from `lg`, so the header stays in view, the rail stays put and the content beside it scrolls on its own (`DetailLayout` `contentRef` is that scrolling content). `divider` draws a 0.5px rule under the white header. Below `lg` everything stacks and the page scrolls. |
| `Pagination`                                                                                                                                                                          | Table Pagination                                                                                                                                                                                                                                                                                                                       | "Showing 1-10 of 24 …", the page box and previous / next.                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `Drawer`                                                                                                                                                                              | Filters                                                                                                                                                                                                                                                                                                                                | 372px sheet on `<dialog>` (`size="wide"`: the 607px sheet of case details): H4 title, round close, buttons pinned to the bottom.                                                                                                                                                                                                                                                                                                                                                  |
| `AccordionSection`, `CheckboxGroup`, `Checkbox`                                                                                                                                       | Filters, Field/Check box                                                                                                                                                                                                                                                                                                               | Collapsible filter sections with a count, and check boxes with an optional "All".                                                                                                                                                                                                                                                                                                                                                                                                 |
| `RadioList`                                                                                                                                                                           | –                                                                                                                                                                                                                                                                                                                                      | Titled plain radios (`divider={false}` inside a modal or a section).                                                                                                                                                                                                                                                                                                                                                                                                              |
| `HeroPanel`, `HeroCard`, `HeroMetric`, `HeroStatusRow`, `HeroCountRow`, `HeroBarRow`, `HeroBanner`                                                                                    | Hero                                                                                                                                                                                                                                                                                                                                   | The blue band with its circles, the summary cards (Case Breakdown rows, Risk Tracker bars) and the "Emerging trend" banner. Rows take `onSelect` so every number leads to its cases.                                                                                                                                                                                                                                                                                              |
| `AppHeader` `tone="tinted"`                                                                                                                                                           | Nav                                                                                                                                                                                                                                                                                                                                    | The signed-in header on Blue · 10; `notifications.unread` shows the badge, `notifications.panel` + `expanded` show a panel under the bell.                                                                                                                                                                                                                                                                                                                                        |
| `NotificationsPanel`, `NotificationCard`                                                                                                                                              | Notifications                                                                                                                                                                                                                                                                                                                          | The panel under the bell: title, All / Unread switch, sections of white cards with an unread dot, the time, the message and an action.                                                                                                                                                                                                                                                                                                                                            |
| `Toggletip`                                                                                                                                                                           | 16/info                                                                                                                                                                                                                                                                                                                                | Info button that shows a note on click (not hover).                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `IconButton`, `IconButtonAnchor`, `IconButtonLink`                                                                                                                                    | IconButton                                                                                                                                                                                                                                                                                                                             | 28px round icon button (`round`, `square` row toggle, `squareLight`, `more` the 32px More button, `onDark`) as a button, `<a>` or router link. `SimpleDropdown` is the DS Dropdown (7509:1846) that heads a sortable column.                                                                                                                                                                                                                                                      |
| `Pill`, `Tag`, `ProgressBar`, `FilterChip`, `RowLink`, `EmptyState`, `Skeleton`                                                                                                       | –                                                                                                                                                                                                                                                                                                                                      | Packet chips, small labels, the 6px bar, applied filters, a row's title link, empty and loading states.                                                                                                                                                                                                                                                                                                                                                                           |

Glyphs (`ArrowForwardGlyph`, `ArrowRightGlyph`, `ChevronDownGlyph`, `InfoGlyph`, `SearchGlyph`,
`FilterGlyph`, `CloseGlyph`, `CheckGlyph`, and the rail's `HomeStorageGlyph`, `DataTableGlyph`, `DraftGlyph`, `ListAltGlyph`, `EventNoteGlyph`) are the Figma SVGs drawn through a CSS mask in the current
text colour, so they take the component's colour in every state; they accept the same props as the
Material icons below.

## Detail-page components

The Command Center's Case Details (`apps/web-internal/src/features/case`), from Figma **McKesson
Wireframes**, V1 Left Rail / Overview (`w8pbe9j6HJJEOZZUqOuYSl`, 1623:2526). Every value is a token
in the Case Details block of `tokens.css` (`--side-nav-*`, `--panel-*`, `--status-*`,
`--initials-*`).

| Component                                                  | What it is                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ---------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DetailLayout`                                             | The left rail beside the page's content; they stack below `lg`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `SideNav`, `SideNavTitle`, `SideNavSection`, `SideNavLink` | The left rail (Blue · 10 with a 0.5px edge, 356px, its content 80px in under the header's logo): a `header` (back link, `SideNavTitle`: the record's name as the page's h1 over an eyebrow line, its state), then its blocks 20px apart. `SideNavSection` is a list of router links, named for assistive technology only. A link is 40px tall with 8px corners, an `icon` (16px, the rail glyphs), a `count` in a Number Badge (`urgent`: a red count tag) and an optional `meta` status line. Taller than the window, the rail scrolls on its own. |
| `SideNavAnchor`                                            | The same item as a plain `<a>`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `Panel`, `PanelCard`                                       | A titled section on the tint (optional count and description) and the white 12px cards inside it.                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `StepList`                                                 | Milestones in order: done, the next one (marked "· Next"), to do, blocked. The other states are said to screen readers. `connected` joins the steps with a line in each step's colour (the milestone columns).                                                                                                                                                                                                                                                                                                                                      |
| `PanelHeading`, `PanelText`                                | A sub-heading (`size="sm"` 14/20) and a line of muted supporting text inside a panel or a drawer; `PanelText` takes an `id` so a control can name it with `aria-describedby`.                                                                                                                                                                                                                                                                                                                                                                       |
| `DetailList`, `DetailRow`                                  | Label on the left, value (and a smaller note) on the right, with hairlines between rows.                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `SideNavAccordion`, `SideNavPerson`                        | A block of the rail that folds away ("Owners & contacts", "Functions"): a 0.5px rule above and below, an eyebrow title with a chevron, then its rows 20px apart and a `footer` link ("View all contacts"). `SideNavPerson`: 40px round initials, the label over the name, an `after` tag.                                                                                                                                                                                                                                                           |
| `Initials`                                                 | A person without a photo: first and last initial on Light Blue · 40 (`tone="strong"`: white on Navy). Round: 32px (`sm`), 36px (`md`) or 40px (`lg`, the rail's people).                                                                                                                                                                                                                                                                                                                                                                            |
| `StatusDot`                                                | An 8px dot in a pill tone.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `CountTag` `urgent`                                        | The count tag in red, for failing or overdue items.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `OpenInNewIcon`, `MailIcon`, `CallIcon`                    | Material Symbols added for this page: a link that opens another system, and the ways to reach a person.                                                                                                                                                                                                                                                                                                                                                                                                                                             |

### Overview blocks

The body of the record's page, from Figma **UI - case details** (`pjPDLqILf2QKbrQPaSWgsF`,
197:32698): titled sections straight on the page. Tokens: `--page-section-*`, `--glance-tile-*`,
`--carousel-*`, `--progress-card-*`, `--milestones-*`, `--step-*`, `--alert-paused-*`. All are in
the gallery under "Detail page".

| Component                                                                                                | What it is                                                                                                                                                                                                                                                                           |
| -------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `PageSections`, `PageSection`                                                                            | The sections, 56px apart; each a region with an H5 title (20/28 Medium) and an optional line under it.                                                                                                                                                                               |
| `Alert` as an action item                                                                                | `type="paused"` (Navy · 5, pause circle), `size="l"` without actions, `actionsAlign="end"`, and `live={false}` for an alert that is page content and must not be announced. Filter them with `SegmentedControl`.                                                                     |
| `Carousel`                                                                                               | A named list of tiles in one row. When they do not fit, the row scrolls sideways (touch, keyboard, or the two round arrow buttons) and a 4px track shows the position. Give it `labels` for the arrows.                                                                              |
| `GlanceTile`                                                                                             | A 293px white tile, 312px tall at least, with an eyebrow title, an `aside` (a status badge) and a `footer` (a link) pinned to the bottom. It clips what does not fit; with `fit` it grows to show everything and the row's other tiles grow with it. A list item named by its title. |
| `TilePerson`, `TileFact`, `TileRows` / `TileRow`, `TileEntries` / `TileEntry`, `TileDivider`, `TileText` | What goes in a tile: a person (round initials on Navy, part, name); a label over its value; label and value rows (`muted` for "Not created"); dated entries (who, when, what); a hairline; a line of grey text.                                                                      |
| `TileRecordLink`                                                                                         | A row's value as a link to the record in another system: the number and the 16px open-in-new icon, in a new tab. Only an https address becomes a link; anything else is shown as text.                                                                                               |
| `TileState`, `TileContacts` / `TileContact`, `TileFooter`                                                | A state over what is known about it ("Active" over "Signed in 1 day ago"); the ways to reach a person, each a 16px near-black icon and a link (S Medium), 20px apart; the foot of a tile: a hairline, then its link.                                                                 |
| `ProgressCard`, `ProgressCircle`                                                                         | One function's progress: its name over a status (a `StatusBadge`) beside the DS progress circle; the card's outline takes the status colour. `note` is a tooltip and read by screen readers. `RingStat` draws the same circle.                                                       |
| `Milestones`, `MilestoneColumn`                                                                          | One white card of columns with a hairline between them; each column a title, a count ("1 / 3"), a status and its steps (`StepList connected`). They stack below `md`.                                                                                                                |
| `FieldError`                                                                                             | The error under a control that has no error text of its own (a radio group, a list of people).                                                                                                                                                                                       |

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
