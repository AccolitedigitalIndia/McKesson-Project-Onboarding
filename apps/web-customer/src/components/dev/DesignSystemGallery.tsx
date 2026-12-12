// Author: Mehzabeen Malik
//
// Dev-only gallery of the design system (@mckesson/design-tokens and @mckesson/ui):
// the foundations and every component in each of its states, on one page.
// Registered at /dev/design-system in development builds only (see
// routes/dev/design-system.tsx). Hover, focus and keyboard states are live:
// hover or Tab through the page to see them.

import {
  Alert,
  ArrowBackIosNewIcon,
  ArrowForwardIosIcon,
  Button,
  ButtonAnchor,
  ButtonLink,
  CheckIcon,
  Chevron,
  CodeInput,
  Divider,
  ErrorIcon,
  InfoIcon,
  Intro,
  LegalSection,
  LegalText,
  LockIcon,
  Modal,
  PasswordField,
  PillIcon,
  ProgressRing,
  RadioCard,
  RadioCardGroup,
  StatusMessage,
  TextAnchor,
  TextButton,
  TextField,
  TextLink,
  VerifiedIcon,
  VisibilityIcon,
  VisibilityOffIcon,
  WarningIcon,
  WorkspaceLoading,
  type IconProps,
} from "@mckesson/ui";
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { PasswordRules } from "../signin/PasswordRules";
import { SignInFooter } from "../signin/SignInLayout";

const SECTIONS = [
  ["colors", "Color"],
  ["typography", "Typography"],
  ["grid", "Grid"],
  ["icons", "Icons"],
  ["buttons", "Buttons"],
  ["links", "Links"],
  ["fields", "Fields"],
  ["code", "One-time code"],
  ["radio", "Radio cards"],
  ["alerts", "Alerts"],
  ["modal", "Modal"],
  ["feedback", "Feedback and progress"],
  ["footer", "Footer"],
  ["legal-page", "Legal page"],
  ["status-page", "Status page"],
] as const;

const FAMILIES = [
  "navy",
  "mckesson-blue",
  "blue",
  "teal",
  "orange",
  "red",
  "gray",
  "neutral",
] as const;
const STEPS = [100, 80, 60, 40, 20, 10] as const;
const SINGLES = ["off-blue", "white", "black"] as const;

// Written out in full so Tailwind sees each class: a semantic color's variable
// is only in the CSS once some class uses it.
const SEMANTIC = [
  ["content-default", "bg-content-default"],
  ["content-muted", "bg-content-muted"],
  ["content-brand", "bg-content-brand"],
  ["content-link", "bg-content-link"],
  ["content-disabled", "bg-content-disabled"],
  ["content-inverse", "bg-content-inverse"],
  ["content-error", "bg-content-error"],
  ["surface-default", "bg-surface-default"],
  ["surface-subtle", "bg-surface-subtle"],
  ["surface-brand", "bg-surface-brand"],
  ["surface-inverse", "bg-surface-inverse"],
  ["surface-disabled", "bg-surface-disabled"],
  ["border-default", "bg-border-default"],
  ["border-interactive", "bg-border-interactive"],
  ["border-error", "bg-border-error"],
  ["status-error", "bg-status-error"],
  ["status-error-subtle", "bg-status-error-subtle"],
] as const;

const TYPE_STYLES = [
  ["type-h1", "Heading 1", "40/48 → 56/64 Medium"],
  ["type-h2", "Heading 2", "32/44 → 44/56 Medium"],
  ["type-h3", "Heading 3", "28/36 → 32/44 Medium"],
  ["type-h4", "Heading 4", "22/32 → 24/32 Medium"],
  ["type-h5", "Heading 5", "20/28 Medium"],
  ["type-body-xl", "Body XL", "18/24 Regular"],
  ["type-body-l", "Body L", "16/24 Regular"],
  ["type-body-m", "Body M", "14/24 Regular"],
  ["type-body-s", "Body S", "12/16 Regular"],
  ["type-eyebrow-m", "Eyebrow M", "14/24 Medium, uppercase"],
  ["type-eyebrow-s", "Eyebrow S", "12/16 Medium, uppercase"],
] as const;

const ICONS: Array<[string, ComponentType<IconProps>]> = [
  ["CheckIcon", CheckIcon],
  ["ErrorIcon", ErrorIcon],
  ["InfoIcon", InfoIcon],
  ["WarningIcon", WarningIcon],
  ["VerifiedIcon", VerifiedIcon],
  ["LockIcon", LockIcon],
  ["VisibilityIcon", VisibilityIcon],
  ["VisibilityOffIcon", VisibilityOffIcon],
  ["PillIcon", PillIcon],
  ["ArrowBackIosNewIcon", ArrowBackIosNewIcon],
  ["ArrowForwardIosIcon", ArrowForwardIosIcon],
];

const LOREM =
  "Lorem ipsum dolor sit amet consectetur. Viverra aliquam velit nunc elementum. Eget integer morbi amet integer et vulputate.";

/** Reads the custom properties' values once mounted, so the swatches show what the CSS defines. */
function useCssVars(names: readonly string[]): Record<string, string> {
  const [values, setValues] = useState<Record<string, string>>({});
  useEffect(() => {
    const style = getComputedStyle(document.documentElement);
    setValues(
      Object.fromEntries(names.map((n) => [n, style.getPropertyValue(n).trim().toUpperCase()])),
    );
  }, [names]);
  return values;
}

const PRIMITIVE_VARS = [
  ...FAMILIES.flatMap((f) => STEPS.map((s) => `--color-mck-${f}-${s}`)),
  ...SINGLES.map((s) => `--color-mck-${s}`),
];
const SEMANTIC_VARS = SEMANTIC.map(([name]) => `--color-${name}`);

function Section({
  id,
  title,
  intro,
  children,
}: {
  id: string;
  title: string;
  intro?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-title`}
      className="border-border-default scroll-mt-6 border-t pt-10"
    >
      <h2 id={`${id}-title`} className="type-h3 text-content-brand">
        {title}
      </h2>
      {intro && <p className="type-body-m text-content-muted mt-2 max-w-3xl">{intro}</p>}
      <div className="mt-6 flex flex-col gap-8">{children}</div>
    </section>
  );
}

/** One labelled example: the state's name above it. */
function Example({
  label,
  children,
  className,
}: {
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={className}>
      <p className="type-eyebrow-s text-content-muted mb-3">{label}</p>
      {children}
    </div>
  );
}

function Swatch({
  name,
  cssVar,
  className,
  value,
}: {
  name: string;
  cssVar?: string;
  className?: string;
  value?: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <div
        className={`border-border-default h-14 rounded-lg border ${className ?? ""}`}
        style={cssVar ? { background: `var(${cssVar})` } : undefined}
      />
      <span className="type-body-s text-content-default font-medium">{name}</span>
      <span className="type-body-s text-content-muted font-mono">{value || "…"}</span>
    </div>
  );
}

function Colors() {
  const primitives = useCssVars(PRIMITIVE_VARS);
  const semantic = useCssVars(SEMANTIC_VARS);
  return (
    <Section
      id="colors"
      title="Color"
      intro={
        <>
          Primitives are <code>mck-</code> classes (<code>bg-mck-navy-100</code>); prefer the
          semantic tokens (<code>text-content-link</code>, <code>bg-surface-subtle</code>) in
          screens.
        </>
      }
    >
      {FAMILIES.map((family) => (
        <Example key={family} label={family}>
          <div className="grid grid-cols-3 gap-4 sm:grid-cols-6">
            {STEPS.map((step) => {
              const cssVar = `--color-mck-${family}-${step}`;
              return (
                <Swatch
                  key={step}
                  name={`${family}-${step}`}
                  cssVar={cssVar}
                  value={primitives[cssVar]}
                />
              );
            })}
          </div>
        </Example>
      ))}
      <Example label="Singles">
        <div className="grid grid-cols-3 gap-4 sm:grid-cols-6">
          {SINGLES.map((s) => (
            <Swatch
              key={s}
              name={s}
              cssVar={`--color-mck-${s}`}
              value={primitives[`--color-mck-${s}`]}
            />
          ))}
        </div>
      </Example>
      <Example label="Gradients">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="bg-gradient-navy type-body-m text-content-inverse rounded-lg p-4">
            bg-gradient-navy
          </div>
          <div className="bg-gradient-tan type-body-m text-content-default rounded-lg p-4">
            bg-gradient-tan
          </div>
        </div>
      </Example>
      <Example label="Semantic">
        <div className="grid grid-cols-3 gap-4 sm:grid-cols-6">
          {SEMANTIC.map(([name, className]) => (
            <Swatch
              key={name}
              name={name}
              className={className}
              value={semantic[`--color-${name}`]}
            />
          ))}
        </div>
      </Example>
    </Section>
  );
}

function Typography() {
  return (
    <Section
      id="typography"
      title="Typography"
      intro="Libre Franklin. Headings switch from the mobile to the desktop size at 1024px; resize the window to see it. Add font-medium or font-semibold to body styles for the heavier weights."
    >
      <div className="flex flex-col gap-5">
        {TYPE_STYLES.map(([cls, name, spec]) => (
          <div key={cls} className="grid gap-1 sm:grid-cols-[12rem_1fr] sm:items-baseline">
            <div>
              <code className="type-body-s text-content-brand">{cls}</code>
              <p className="type-body-s text-content-muted">{spec}</p>
            </div>
            <p className={`${cls} text-content-brand`}>{name} — The quick brown fox</p>
          </div>
        ))}
      </div>
    </Section>
  );
}

function Grid() {
  return (
    <Section
      id="grid"
      title="Grid"
      intro="page-grid: 4 columns on mobile, 12 from 1024px, 24px gutters. page-container centres a 1224px column with 25px side margins."
    >
      <div className="page-grid">
        {Array.from({ length: 12 }, (_, i) => (
          <div
            key={i}
            className={`bg-mck-blue-20 type-body-s text-content-brand h-16 items-center justify-center rounded ${i < 4 ? "flex" : "hidden lg:flex"}`}
          >
            {i + 1}
          </div>
        ))}
      </div>
    </Section>
  );
}

function Icons() {
  return (
    <Section
      id="icons"
      title="Icons"
      intro="Google Material Symbols, Outlined, weight 400, fill 0. Decorative and filled with currentColor; size sets width and height (default 24)."
    >
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-6">
        {ICONS.map(([name, Icon]) => (
          <div
            key={name}
            className="border-border-default flex flex-col items-center gap-2 rounded-lg border p-4"
          >
            <Icon className="text-content-brand" />
            <code className="type-body-s text-content-muted">{name}</code>
          </div>
        ))}
      </div>
      <Example label="Chevron (16px): left, right, up, down">
        <div className="text-mck-navy-80 flex gap-4">
          <Chevron direction="left" className="size-4" />
          <Chevron direction="right" className="size-4" />
          <Chevron direction="up" className="size-4" />
          <Chevron direction="down" className="size-4" />
        </div>
      </Example>
    </Section>
  );
}

function Buttons() {
  return (
    <Section
      id="buttons"
      title="Buttons"
      intro="Hover, press and Tab to see the hover, active and focus states."
    >
      {(["primary", "secondary", "tertiary"] as const).map((variant) => (
        <Example key={variant} label={variant}>
          <div className="flex flex-wrap items-center gap-4">
            <Button variant={variant}>Button</Button>
            <Button variant={variant} chevron="left">
              Back
            </Button>
            <Button variant={variant} chevron="right">
              Continue
            </Button>
            <Button variant={variant} disabled>
              Disabled
            </Button>
          </div>
        </Example>
      ))}
      <Example label="Full width, busy (aria-disabled), as links">
        <div className="flex max-w-sm flex-col gap-4">
          <Button fullWidth>Full width</Button>
          <Button fullWidth aria-disabled="true">
            Verifying…
          </Button>
          <ButtonLink to="/dev/design-system" hash="links" variant="secondary" chevron="right">
            ButtonLink (router)
          </ButtonLink>
          <ButtonAnchor href="https://www.mckesson.com" variant="secondary">
            ButtonAnchor (external)
          </ButtonAnchor>
          <ButtonAnchor href={undefined} unavailableHint="This link isn't available yet." fullWidth>
            Not configured yet
          </ButtonAnchor>
        </div>
      </Example>
    </Section>
  );
}

function Links() {
  return (
    <Section id="links" title="Links">
      {(["primary", "secondary"] as const).map((variant) => (
        <Example key={variant} label={variant}>
          <div className="flex flex-wrap items-center gap-6">
            <TextLink to="/dev/design-system" hash="buttons" variant={variant}>
              Link
            </TextLink>
            <TextLink to="/dev/design-system" hash="buttons" variant={variant} chevron="left">
              Back
            </TextLink>
            <TextLink to="/dev/design-system" hash="buttons" variant={variant} chevron="right">
              Next
            </TextLink>
            <TextAnchor href="https://www.mckesson.com" variant={variant}>
              External
            </TextAnchor>
            <TextAnchor href="/" variant={variant} disabled>
              Disabled
            </TextAnchor>
          </div>
        </Example>
      ))}
      <Example label="Inline, and TextButton">
        <div className="flex flex-col gap-4">
          <LegalText>
            By continuing you agree to the{" "}
            <TextAnchor variant="inline" href="https://www.mckesson.com">
              Terms of Use
            </TextAnchor>
            .
          </LegalText>
          <div className="flex gap-6">
            <TextButton>Use a different email</TextButton>
            <TextButton chevron="right">Resend</TextButton>
            <TextButton aria-disabled="true">Resend (busy)</TextButton>
          </div>
        </div>
      </Example>
    </Section>
  );
}

function Fields() {
  return (
    <Section
      id="fields"
      title="Fields"
      intro="Click into a field for the typing state; hover for the darker border."
    >
      <div className="grid max-w-3xl gap-x-8 gap-y-10 sm:grid-cols-2">
        <Example label="Default (label inside)">
          <TextField
            id="ds-default"
            label="First Name"
            helperText="Please provide your first name"
          />
        </Example>
        <Example label="Filled">
          <TextField
            id="ds-filled"
            label="First Name"
            helperText="Please provide your first name"
            defaultValue="Paul Perryman"
          />
        </Example>
        <Example label="Valid (status=valid)">
          <TextField
            id="ds-valid"
            label="First Name"
            helperText="Please provide your first name"
            defaultValue="Paul Perryman"
            status="valid"
          />
        </Example>
        <Example label="Success (status=success)">
          <TextField
            id="ds-success"
            label="First Name"
            helperText="Please provide your first name"
            defaultValue="Paul Perryman"
            status="success"
          />
        </Example>
        <Example label="Error">
          <TextField
            id="ds-error"
            label="First Name"
            defaultValue="Paul Perryman"
            errorText="Please provide your first name"
          />
        </Example>
        <Example label="Disabled">
          <TextField
            id="ds-disabled"
            label="First Name"
            helperText="Please provide your first name"
            defaultValue="Paul Perryman"
            disabled
          />
        </Example>
        <Example label="Password">
          <PasswordField
            id="ds-password"
            label="Password"
            showLabel="Show password"
            hideLabel="Hide password"
            defaultValue="correct horse"
          />
        </Example>
        <Example label="Password, error">
          <PasswordField
            id="ds-password-error"
            label="Password"
            showLabel="Show password"
            hideLabel="Hide password"
            errorText="That password isn't right"
          />
        </Example>
        <Example label="Password with live rules (RequirementList)">
          <PasswordWithRules />
        </Example>
      </div>
    </Section>
  );
}

// 2.8 / 3.8: each rule turns into a check as the password meets it.
function PasswordWithRules() {
  const [password, setPassword] = useState("");
  return (
    <div className="flex flex-col gap-4">
      <PasswordField
        id="ds-password-rules"
        label="Create Password"
        showLabel="Show password"
        hideLabel="Hide password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        aria-describedby="ds-password-rules-list"
      />
      <PasswordRules id="ds-password-rules-list" password={password} />
    </div>
  );
}

function Code() {
  const [code, setCode] = useState("");
  return (
    <Section
      id="code"
      title="One-time code"
      intro="Type, paste or use Backspace and the arrow keys."
    >
      <div className="flex max-w-md flex-col gap-8">
        <Example label="Default (interactive)">
          <CodeInput
            value={code}
            onChange={setCode}
            label="Verification code"
            digitLabel={(n) => `Digit ${n} of 6`}
          />
        </Example>
        <Example label="Error">
          <CodeInput
            value="123456"
            onChange={() => {}}
            label="Code, error"
            digitLabel={(n) => `Error digit ${n}`}
            invalid
          />
        </Example>
        <Example label="Disabled">
          <CodeInput
            value="123456"
            onChange={() => {}}
            label="Code, disabled"
            digitLabel={(n) => `Disabled digit ${n}`}
            disabled
          />
        </Example>
      </div>
    </Section>
  );
}

function RadioCards() {
  const [method, setMethod] = useState<"passkey" | "password" | null>("passkey");
  return (
    <Section
      id="radio"
      title="Radio cards"
      intro="Click a card, or Tab in and use the arrow keys (focus ring). Hover an unselected card."
    >
      <div className="grid max-w-4xl gap-8 lg:grid-cols-2">
        <RadioCardGroup
          name="ds-method"
          legend="How you'll sign in"
          value={method}
          onChange={setMethod}
        >
          <RadioCard
            value="password"
            title="Password"
            description="Create a password. You'll confirm it with a code from an authenticator app."
          />
          <RadioCard
            value="passkey"
            title="Passkey"
            tag="Recommended"
            description="Use your face, fingerprint, or a device PIN. Nothing to remember or type."
          />
        </RadioCardGroup>
        <div className="flex flex-col gap-8">
          <RadioCardGroup
            name="ds-error"
            legend="Error"
            value={null}
            onChange={() => {}}
            errorText="Choose how you'll sign in."
          >
            <RadioCard
              value="passkey"
              title="Passkey"
              tag="Recommended"
              description="Use your face, fingerprint, or a device PIN."
            />
          </RadioCardGroup>
          <RadioCardGroup name="ds-disabled" legend="Disabled" value={null} onChange={() => {}}>
            <RadioCard
              value="passkey"
              title="Passkey"
              tag="Not available"
              description="This browser can't create a passkey."
              disabled
            />
          </RadioCardGroup>
        </div>
      </div>
    </Section>
  );
}

function Alerts() {
  return (
    <Section
      id="alerts"
      title="Alerts"
      intro="Error and warning are announced at once (role=alert); info and success politely (role=status)."
    >
      <div className="grid max-w-4xl gap-6 lg:grid-cols-2">
        <Alert type="info" title="Informational">
          {LOREM}
        </Alert>
        <Alert type="warning" title="Warning">
          {LOREM}
        </Alert>
        <Alert type="error" title="Error">
          {LOREM}
        </Alert>
        <Alert type="success" title="Success">
          {LOREM}
        </Alert>
        <Alert>Without a title: too many attempts. Try again in 15 minutes.</Alert>
      </div>
    </Section>
  );
}

function Modals() {
  const [open, setOpen] = useState<"center" | "start" | null>(null);
  const close = () => setOpen(null);
  return (
    <Section
      id="modal"
      title="Modal"
      intro="A white card on the solid Gray · 40 overlay (--overlay-bg), from the session expiry warning (2399:4878). Escape closes it; a click on the overlay closes it only when closeOnBackdropClick is set. Every modal in the apps uses this component."
    >
      <div className="flex flex-wrap gap-4">
        <Button variant="secondary" onClick={() => setOpen("center")}>
          Show modal
        </Button>
        <Button variant="secondary" onClick={() => setOpen("start")}>
          Show form modal (align start)
        </Button>
      </div>
      <Modal
        open={open === "center"}
        onClose={close}
        title="Your session is about to expire"
        description="For your security, you'll be signed out due to inactivity. Any unsaved changes may be lost."
      >
        <div className="flex flex-col items-center gap-2">
          <p className="type-h1 text-(--modal-title) tabular-nums">4:47</p>
          <p className="type-body-xl">Remaining</p>
        </div>
        <div className="flex w-full flex-col items-center gap-4">
          <Button fullWidth onClick={close}>
            Stay logged in
          </Button>
          <TextButton chevron="right" onClick={close}>
            Sign out
          </TextButton>
        </div>
      </Modal>
      <Modal
        open={open === "start"}
        onClose={close}
        closeOnBackdropClick
        align="start"
        title="Request more information"
        description="Describe what's missing. The note is shared with the customer."
      >
        <TextField id="gallery-modal-note" label="Note" />
        <div className="flex justify-end gap-3">
          <Button variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button onClick={close}>Send request</Button>
        </div>
      </Modal>
    </Section>
  );
}

function FeedbackAndProgress() {
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!loading) return;
    const timer = setTimeout(() => setLoading(false), 3000);
    return () => clearTimeout(timer);
  }, [loading]);
  return (
    <Section id="feedback" title="Feedback and progress">
      <div className="flex max-w-md flex-col gap-6">
        <Example label="Intro, StatusMessage, Divider">
          <div className="flex flex-col gap-4">
            <Intro>We sent a 6-digit code to p•••@patelophthalmology.example.</Intro>
            <StatusMessage>We've sent a new code.</StatusMessage>
            <Divider />
          </div>
        </Example>
        <Example label="ProgressRing (48 and 104)">
          <div className="flex items-center gap-6">
            <ProgressRing size={48} />
            <ProgressRing size={104} />
          </div>
        </Example>
        <Example label="WorkspaceLoading (full screen, 3 seconds)">
          <Button variant="secondary" onClick={() => setLoading(true)}>
            Show workspace loading
          </Button>
        </Example>
      </div>
      {loading && (
        <WorkspaceLoading title="Setting up your workspace…" body="Reading your access." />
      )}
    </Section>
  );
}

function Footer() {
  return (
    <Section
      id="footer"
      title="Footer"
      intro="UnauthFooter: the one footer on every page before sign-in. The copyright, then the four links spread across the 577px column the sign-in card also uses. Shown here as the app renders it, on the unauthenticated page background."
    >
      <div className="bg-(--unauth-page-bg) rounded-lg px-4 pt-8">
        <SignInFooter />
      </div>
    </Section>
  );
}

function StatusPageTemplate() {
  return (
    <Section
      id="status-page"
      title="Status page"
      intro="StatusPage: the page for a message to someone signed in, such as no permission, a role being set up, a page they can't open, or an error (2533:3995). The white header has the logo and the account (AppHeader); the 608px card in the middle of the blue-10 page is the modal's card: an H4 title, M Regular text, then a full-width button and a link. In the apps, use SignedInStatusPage (customer) or StaffStatusPage (staff), which add the logo and the signed-in account."
    >
      <p className="type-body-m">
        <TextLink to="/dev/status-page" chevron="right">
          See the whole page
        </TextLink>
      </p>
    </Section>
  );
}

function LegalPageTemplate() {
  return (
    <Section
      id="legal-page"
      title="Legal page"
      intro="LegalPage: the page template for terms, privacy notices and other legal text (2535:4230). The blue-10 logo header, an optional back link, then a 607px column on white: the title (H4), the last-updated line (Eyebrow S) and LegalSections, each an M Bold heading over M Regular paragraphs in Navy · 100, 24px apart. In the app, use LegalPageLayout, which adds the logo, Back to sign in and the common footer."
    >
      <p className="type-body-m">
        <TextLink to="/dev/legal-page" chevron="right">
          See the whole page
        </TextLink>
      </p>
      <div className="max-w-(--legal-content-width) text-(--legal-fg) border-border-default rounded-lg border p-6">
        <LegalSection heading="1.1. Introduction and Acceptance">
          <p>
            A section of M Regular text with a <a href="https://www.mckesson.com/">link</a>{" "}
            underlined in the text colour, and <strong>bold text</strong> where the document needs
            it.
          </p>
          <p>A second paragraph, 5px below the first.</p>
        </LegalSection>
      </div>
    </Section>
  );
}

export function DesignSystemGallery() {
  return (
    <div className="bg-surface-default min-h-screen">
      <header className="bg-gradient-navy text-content-inverse">
        <div className="page-container py-10">
          <p className="type-eyebrow-s opacity-80">Development only</p>
          <h1 className="type-h2 mt-1">McKesson design system</h1>
          <p className="type-body-m mt-2 max-w-2xl opacity-90">
            Tokens from @mckesson/design-tokens and components from @mckesson/ui, as built from the
            Figma file Client-McKesson.com-Design-System-2026.
          </p>
          <nav aria-label="Sections" className="mt-6">
            <ul className="flex flex-wrap gap-x-5 gap-y-2">
              {SECTIONS.map(([id, label]) => (
                <li key={id}>
                  <a
                    href={`#${id}`}
                    className="type-body-m text-content-inverse underline-offset-4 hover:underline"
                  >
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      </header>
      <main className="page-container flex flex-col gap-12 py-12">
        <Colors />
        <Typography />
        <Grid />
        <Icons />
        <Buttons />
        <Links />
        <Fields />
        <Code />
        <RadioCards />
        <Alerts />
        <Modals />
        <FeedbackAndProgress />
        <Footer />
        <LegalPageTemplate />
        <StatusPageTemplate />
      </main>
    </div>
  );
}

export default DesignSystemGallery;
