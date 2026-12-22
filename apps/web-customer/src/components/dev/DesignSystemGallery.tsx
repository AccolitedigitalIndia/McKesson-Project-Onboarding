// Author: Mehzabeen Malik
//
// Dev-only gallery of the design system (@mckesson/design-tokens and @mckesson/ui):
// the foundations and every component in each of its states, on one page.
// Registered at /dev/design-system in development builds only (see
// routes/dev/design-system.tsx). Hover, focus and keyboard states are live:
// hover or Tab through the page to see them.

import {
  Alert,
  AccordionSection,
  AppHeader,
  ArrowForwardGlyph,
  ArrowForwardIcon,
  CheckboxGroup,
  CountTag,
  FilterGlyph,
  NotificationCard,
  NotificationsPanel,
  Pagination,
  PriorityBadge,
  StatusBadge,
  CircleIcon,
  CloseIcon,
  DataTable,
  DescriptionIcon,
  Drawer,
  EditIcon,
  EmptyState,
  ExpandLessIcon,
  ExpandMoreIcon,
  MoreHorizIcon,
  NumberBadge,
  SimpleDropdown,
  FilterChip,
  GridViewIcon,
  HeroBanner,
  HeroBarRow,
  HeroCard,
  HeroCountRow,
  HeroStatusRow,
  HeroMetric,
  HeroPanel,
  CallIcon,
  IconButton,
  MailIcon,
  ListIcon,
  PauseIcon,
  Pill,
  ProgressBar,
  RadioList,
  ScheduleIcon,
  SearchField,
  SearchIcon,
  SegmentedControl,
  ShippingIcon,
  SideNavAccordion,
  DataTableGlyph,
  DraftGlyph,
  EventNoteGlyph,
  HomeStorageGlyph,
  ListAltGlyph,
  SideNavPerson,
  Skeleton,
  Tabs,
  Tag,
  TaskAltIcon,
  Toggletip,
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
  TextArea,
  TextField,
  TextLink,
  VerifiedIcon,
  VisibilityIcon,
  VisibilityOffIcon,
  WarningIcon,
  WorkspaceLoading,
  type IconProps,
  ProgressStat,
  RingStat,
  SummaryBand,
  TabDescription,
  RecordCardGrid,
  RecordCard,
  CellText,
  SummaryCard,
  SummaryColumn,
  SummaryColumns,
  SummaryField,
  SummaryPanel,
  SummaryText,
  ToneText,
  Carousel,
  DetailList,
  DetailRow,
  FieldError,
  GlanceTile,
  MilestoneColumn,
  Milestones,
  PageSection,
  PageSections,
  Panel,
  PanelCard,
  PanelHeading,
  PanelText,
  ProgressCard,
  ProgressCircle,
  StatusDot,
  StepList,
  TileDivider,
  TileEntries,
  TileEntry,
  TileFact,
  TileContact,
  TileContacts,
  TileFooter,
  TilePerson,
  TileRecordLink,
  TileState,
  TileRow,
  TileRows,
  TileText,
  DetailLayout,
  OpenInNewIcon,
  SideNav,
  SideNavAnchor,
  SideNavSection,
  SideNavTitle,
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
  ["work-queue", "Work queue"],
  ["detail-page", "Detail page"],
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
  ["ArrowForwardIcon", ArrowForwardIcon],
  ["SearchIcon", SearchIcon],
  ["CloseIcon", CloseIcon],
  ["ListIcon", ListIcon],
  ["GridViewIcon", GridViewIcon],
  ["ExpandMoreIcon", ExpandMoreIcon],
  ["ExpandLessIcon", ExpandLessIcon],
  ["EditIcon", EditIcon],
  ["ScheduleIcon", ScheduleIcon],
  ["PauseIcon", PauseIcon],
  ["CircleIcon", CircleIcon],
  ["DescriptionIcon", DescriptionIcon],
  ["ShippingIcon", ShippingIcon],
  ["TaskAltIcon", TaskAltIcon],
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
        <Example label="Text area (not in the DS file yet)">
          <TextArea
            id="ds-text-area"
            label="Handoff note"
            helperText="Required and permanent. It can't be edited after you submit."
          />
        </Example>
        <Example label="Text area, error">
          <TextArea id="ds-text-area-error" label="Reason" errorText="Required" />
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
        <Alert type="paused" title="Paused">
          On hold: nothing to do until someone else acts.
        </Alert>
        <Alert
          type="error"
          live={false}
          title="Action item · actions at the end"
          actions={
            <Button variant="tertiary" compact>
              Review
            </Button>
          }
          actionsAlign="end"
        >
          An alert that is part of the page (live=false) is not announced. With actions, or
          size=&quot;l&quot;, it is the large size.
        </Alert>
        <FieldError>FieldError: the error under a radio group or a list.</FieldError>
        <Alert>Without a title: too many attempts. Try again in 15 minutes.</Alert>
        <Alert
          type="info"
          title="Advisory · system suggestion"
          actions={
            <>
              <Button variant="tertiary">Nudge</Button>
              <TextButton>Mark as resolved</TextButton>
            </>
          }
        >
          With actions (Button=True): customer has not logged in for 6 days after two reminders.
        </Alert>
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
      intro="A white card over the dimmed page (Navy at 40%, --modal-scrim), from the session expiry warning (2399:4878). Escape closes it; a click on the overlay closes it only when closeOnBackdropClick is set. Every modal in the apps uses this component."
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

const QUEUE_ROWS = [
  { id: "1", practice: "Whitfield Cardiology", owner: "Sam Specialist", progress: 74 },
  { id: "2", practice: "Reeves Family Medicine", owner: "Avery Chen", progress: 78 },
];

function WorkQueue() {
  const [tab, setTab] = useState("queue");
  const [view, setView] = useState("list");
  const [open, setOpen] = useState<Set<string>>(new Set(["2"]));
  const [drawer, setDrawer] = useState(false);
  const [wideDrawer, setWideDrawer] = useState(false);
  const [owner, setOwner] = useState("");
  const [milestones, setMilestones] = useState<string[]>(["not_started"]);
  const [sectionOpen, setSectionOpen] = useState(true);
  return (
    <Section
      id="work-queue"
      title="Work queue"
      intro="The Command Center's queue components (web-internal My Queue), from Figma UI – Dashboard (yi7A9L46xHOnDIuowEom5X). Every value is a --pill-*, --table-*, --hero-*, --notice-* … token; the status icons, priority dots, hero circles and glyphs are the Figma files in @mckesson/design-tokens/icons."
    >
      <Example label="Header: AppHeader tone=tinted, with the bell's unread badge and the NotificationsPanel">
        <div className="pb-[22rem]">
          <AppHeader
            tone="tinted"
            logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
            account={{ initials: "TR", name: "Tiffany Ritz", detail: "Onboarding Specialist" }}
            notifications={{
              label: "Notifications, 1 unread",
              unread: 1,
              expanded: true,
              panel: (
                <NotificationsPanel
                  title="Notifications"
                  closeLabel="Close notifications"
                  onClose={() => {}}
                  filter={
                    <SegmentedControl
                      label="Show"
                      value="all"
                      onChange={() => {}}
                      options={[
                        { value: "all", label: "All Notifications" },
                        { value: "unread", label: "Unread (1)" },
                      ]}
                    />
                  }
                  sections={[
                    {
                      label: "Unread",
                      action: <TextButton>Mark all as read</TextButton>,
                      children: (
                        <NotificationCard
                          unread
                          time="3d ago"
                          action={<Button variant="tertiary">View details</Button>}
                        >
                          Reeves Family Medicine is past its go-live date.
                        </NotificationCard>
                      ),
                    },
                  ]}
                />
              ),
            }}
          />
        </div>
      </Example>
      <Example label="Dashboard hero: HeroPanel, HeroCard, HeroMetric, HeroStatusRow, HeroCountRow, HeroBarRow, HeroBanner">
        <HeroPanel label="Summary" className="rounded-t-2xl">
          <div className="flex items-center gap-4">
            <span className="type-h4">Welcome, Sam Specialist</span>
            <Tag variant="onDark">Onboarding Specialist</Tag>
          </div>
          <div className="mt-6 grid grid-cols-1 gap-6 md:grid-cols-3">
            <HeroCard title="My Queue" footer="Assigned to me">
              <HeroMetric value={8} />
            </HeroCard>
            <HeroCard title="Case Breakdown" footer="10 cases total">
              <HeroStatusRow tone="overdue" label="Overdue" count={1} onSelect={() => {}} />
              <HeroStatusRow tone="at_risk" label="At Risk" count={3} onSelect={() => {}} />
              <HeroStatusRow tone="on_track" label="On Track" count={6} onSelect={() => {}} />
            </HeroCard>
            <HeroCard title="Case Assignment" info="Who needs you." footer="9 cases need attention">
              <HeroCountRow label="Unassigned" count={1} onSelect={() => {}} />
              <HeroCountRow label="Reassigned" count={2} onSelect={() => {}} />
              <HeroCountRow label="Blocked" count={6} onSelect={() => {}} />
            </HeroCard>
            <HeroCard title="Risk Tracker" info="By function." footer="Assigned to me">
              <HeroBarRow
                label="Credit"
                percent={66}
                value="2 of 3"
                suffix="at risk"
                onSelect={() => {}}
              />
              <HeroBarRow label="GPO" percent={0} value="0 of 1" suffix="at risk" />
            </HeroCard>
          </div>
          <HeroBanner
            strong="Emerging trend:"
            text="Credit delays tied to 4 of 7 at risk cases."
            action={{ label: "View Accounts", onClick: () => {} }}
          />
        </HeroPanel>
      </Example>
      <Example label="Side nav accordion (Owners & contacts, with a footer link; Functions, closed) · SideNavPerson · 40px Initials">
        <div className="bg-(--side-nav-bg) w-(--side-nav-width) flex flex-col gap-5 px-6 py-6">
          <SideNavAccordion
            title="Owners & contacts"
            footer={<TextButton chevron="right">View all contacts</TextButton>}
          >
            <SideNavPerson label="Owner" name="Tiffany Ritz" strong after={<Tag>You</Tag>} />
            <SideNavPerson label="Sales rep" name="Rachel Kim" />
            <SideNavPerson label="Primary contact" name="Dana Lee" />
          </SideNavAccordion>
          <SideNavAccordion title="Functions" defaultOpen={false}>
            <SideNavAnchor href="#detail-page" meta="In review" tone="blue">
              Credit & Underwriting
            </SideNavAnchor>
          </SideNavAccordion>
        </div>
      </Example>
      <Example label="StatusBadge (with and without a count, data states) · NumberBadge · PriorityBadge · CountTag">
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge tone="on_track">On Track</StatusBadge>
          <StatusBadge tone="on_track" count={6} wide>
            On Track
          </StatusBadge>
          <StatusBadge tone="needs_review">Needs Review</StatusBadge>
          <StatusBadge tone="validated">Validated</StatusBadge>
          <StatusBadge tone="captured">Captured</StatusBadge>
          <StatusBadge tone="externally_sourced">Externally Sourced</StatusBadge>
          <NumberBadge>6</NumberBadge>
          <NumberBadge variant="blue">6</NumberBadge>
          <StatusBadge tone="at_risk">At Risk</StatusBadge>
          <StatusBadge tone="overdue">Overdue</StatusBadge>
          <StatusBadge tone="info">Unassigned</StatusBadge>
          <StatusBadge tone="overdue" count={1} wide>
            Overdue
          </StatusBadge>
          <PriorityBadge level="high" label="High priority">
            $12M
          </PriorityBadge>
          <PriorityBadge level="medium" label="Medium priority">
            $240K
          </PriorityBadge>
          <PriorityBadge level="standard" label="Standard priority">
            $90K
          </PriorityBadge>
          <CountTag>8</CountTag>
          <CountTag urgent>1</CountTag>
        </div>
      </Example>
      <Example label="Pill: blue, amber, red, teal, gray · Tag · Toggletip">
        <div className="flex flex-wrap items-center gap-3">
          <Pill tone="blue" icon={CheckIcon}>
            On Track
          </Pill>
          <Pill tone="amber" icon={WarningIcon}>
            At Risk
          </Pill>
          <Pill tone="red" icon={ScheduleIcon}>
            Overdue
          </Pill>
          <Pill tone="teal" icon={CheckIcon}>
            Completed
          </Pill>
          <Pill tone="gray" icon={ShippingIcon}>
            Pfizer
          </Pill>
          <Tag>Reassigned to Team Lead</Tag>
          <Toggletip text="Days the case has been with its current team." />
        </div>
      </Example>
      <Example label="ProgressBar: default, amber, red">
        <div className="flex max-w-md flex-col gap-3">
          <ProgressBar value={74} label="On pace" />
          <ProgressBar value={40} label="At risk" tone="amber" />
          <ProgressBar value={50} label="Blocked" tone="red" />
        </div>
      </Example>
      <Example label="Tabs · Button with icon (Filter By) · SearchField · SegmentedControl · FilterChip · IconButton">
        <div className="flex flex-col gap-4">
          <Tabs
            label="Queue views"
            idPrefix="gallery-tab"
            panelId="gallery-panel"
            value={tab}
            onChange={setTab}
            items={[
              { id: "queue", label: "My Queue", count: 8 },
              { id: "all", label: "All Onboarding", count: 16 },
            ]}
          />
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" icon={FilterGlyph} onClick={() => setDrawer(true)}>
              Filter By (1)
            </Button>
            <Button variant="secondary" onClick={() => setWideDrawer(true)}>
              Wide drawer
            </Button>
            <SearchField label="Search by customer" placeholder="Search" />
            <SearchField
              label="Search by customer"
              placeholder="Search"
              value="Patel"
              onChange={() => {}}
              onClear={() => {}}
            />
            <SegmentedControl
              label="View as"
              value={view}
              onChange={setView}
              options={[
                { value: "list", label: "Table" },
                { value: "cards", label: "Cards" },
              ]}
            />
            <FilterChip onRemove={() => {}}>Status: At Risk</FilterChip>
            <IconButton icon={ArrowForwardGlyph} label="Open" />
            <IconButton icon={ExpandMoreIcon} label="Expand" shape="square" />
            <IconButton icon={MoreHorizIcon} label="More actions" shape="more" />
            <SimpleDropdown>Go-Live</SimpleDropdown>
          </div>
        </div>
      </Example>
      <Example label="DataTable: sortable, info, expandable rows, row action, row call to action · Pagination">
        <DataTable
          label="Example queue"
          rows={QUEUE_ROWS}
          rowKey={(r) => r.id}
          sort={{ key: "practice", direction: "asc" }}
          onSort={() => {}}
          columns={[
            {
              key: "practice",
              header: "Practice",
              width: "minmax(175px, 1.4fr)",
              sortable: true,
              cell: (r) => <b>{r.practice}</b>,
            },
            { key: "owner", header: "Owner", width: "150px", sortable: true, cell: (r) => r.owner },
            {
              key: "progress",
              header: "Progress",
              info: "Average of the five functions.",
              width: "120px",
              collapse: 1,
              cell: (r) => <ProgressBar value={r.progress} label={`${r.practice} progress`} />,
            },
          ]}
          expansion={{
            isExpanded: (r) => open.has(r.id),
            onToggle: (r) =>
              setOpen((s) => {
                const next = new Set(s);
                if (next.has(r.id)) next.delete(r.id);
                else next.add(r.id);
                return next;
              }),
            label: (r) => r.practice,
            title: (r) => r.practice,
            action: () => (
              <Button variant="secondary" compact>
                View Full Details
              </Button>
            ),
            render: () => (
              <SummaryPanel
                band={
                  <SummaryBand>
                    <RingStat
                      label="Customer Response"
                      percent={72}
                      tone="on_track"
                      status="On Track"
                    />
                    <RingStat
                      label="Credit & Underwriting"
                      percent={12}
                      tone="at_risk"
                      status="At Risk"
                    />
                    <RingStat label="MDM & Identity" percent={90} tone="overdue" status="Overdue" />
                  </SummaryBand>
                }
              >
                <SummaryCard>
                  <SummaryColumns>
                    <SummaryColumn>
                      <SummaryField label="Overall Progress">
                        <ProgressStat
                          value={50}
                          label="Progress"
                          tone="on_track"
                          status="On Track"
                        />
                      </SummaryField>
                      <SummaryField label="Estimated Value">$12,000,000</SummaryField>
                    </SummaryColumn>
                    <SummaryColumn>
                      <SummaryField label="Field/Specialty">Cardiology</SummaryField>
                      <SummaryField label="Go Live">May 2, 2026</SummaryField>
                    </SummaryColumn>
                  </SummaryColumns>
                </SummaryCard>
                <SummaryCard size="sm">
                  <SummaryField label="Blocker">
                    <SummaryText>
                      Awaiting credit decision <ToneText tone="at_risk">At Risk</ToneText>
                    </SummaryText>
                  </SummaryField>
                </SummaryCard>
              </SummaryPanel>
            ),
          }}
          rowAction={() => <IconButton icon={ArrowForwardGlyph} label="Open" />}
          rowOverlay={(r) =>
            r.id === "2" ? <Button variant="tertiary">Start Onboarding</Button> : null
          }
        />
        <TabDescription>Cards view of the same queue (RecordCardGrid, RecordCard).</TabDescription>
        <RecordCardGrid label="Cases as cards" className="mt-4">
          <RecordCard
            title="Whitfield Cardiology"
            subtitle="Internal Medicine"
            action={<IconButton icon={ArrowForwardGlyph} label="Open Whitfield Cardiology" />}
            fields={[
              {
                key: "priority",
                label: "Priority",
                roomy: true,
                value: (
                  <PriorityBadge level="standard" label="Standard priority">
                    $90K
                  </PriorityBadge>
                ),
              },
              {
                key: "sla",
                label: "SLA Status",
                roomy: true,
                value: <StatusBadge tone="on_track">On Track</StatusBadge>,
              },
              { key: "goLive", label: "Go Live", value: "May 2, 2026" },
              { key: "next", label: "Next Action", value: "Follow up with customer" },
            ]}
          />
          <RecordCard
            title="Reeves Family Medicine"
            subtitle="Family Medicine"
            action={<IconButton icon={ArrowForwardGlyph} label="Open Reeves Family Medicine" />}
            fields={[
              {
                key: "sla",
                label: "SLA Status",
                roomy: true,
                value: <StatusBadge tone="at_risk">At Risk</StatusBadge>,
              },
              {
                key: "goLive",
                label: "Go Live",
                value: <CellText tone="danger">November 29, 2026</CellText>,
              },
              {
                key: "blocker",
                label: "Blocker",
                value: (
                  <CellText tone="muted">
                    Awaiting credit decision <CountTag>+1</CountTag>
                  </CellText>
                ),
              },
            ]}
            footer={<Button variant="tertiary">Start Onboarding</Button>}
          />
        </RecordCardGrid>
        <Pagination
          className="mt-6"
          page={1}
          pageCount={3}
          onPageChange={() => {}}
          summary="Showing 1-10 of 24 assigned cases"
        />
      </Example>
      <Example label="EmptyState · Skeleton">
        <div className="flex flex-col gap-3">
          <EmptyState
            title="Your queue is empty"
            action={<Button variant="secondary">Clear all filters</Button>}
          >
            Cases assigned to you appear here.
          </EmptyState>
          <Skeleton className="h-10" />
        </div>
      </Example>
      <Drawer
        open={drawer}
        onClose={() => setDrawer(false)}
        title="Filters"
        footer={
          <>
            <Button className="flex-1" onClick={() => setDrawer(false)}>
              View Results
            </Button>
            <Button variant="secondary" className="flex-1" onClick={() => setMilestones([])}>
              Clear
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3.5">
          <AccordionSection
            title="Milestone"
            open={sectionOpen}
            onToggle={() => setSectionOpen((o) => !o)}
            count={milestones.length || undefined}
          >
            <CheckboxGroup
              legend="Milestone"
              allLabel="All"
              values={milestones}
              onChange={setMilestones}
              options={[
                { value: "not_started", label: "Not started" },
                { value: "in_progress", label: "In progress" },
                { value: "submitted", label: "Submitted" },
              ]}
            />
          </AccordionSection>
          <AccordionSection title="Owner" open={false} onToggle={() => {}}>
            <RadioList
              legend="Owner"
              name="gallery-owner"
              value={owner}
              onChange={setOwner}
              divider={false}
              options={[
                { value: "", label: "All owners" },
                { value: "avery", label: "Avery Chen" },
              ]}
            />
          </AccordionSection>
        </div>
      </Drawer>
      <Drawer
        open={wideDrawer}
        size="wide"
        onClose={() => setWideDrawer(false)}
        title="Action items"
      >
        <p className="m-0 text-sm">The 607px sheet of the case details page.</p>
      </Drawer>
    </Section>
  );
}

const GALLERY_STEPS = { done: "done", current: "Next", todo: "not started", blocked: "blocked" };
const GALLERY_MILESTONES = [
  { label: "Customer intake complete", state: "done" as const },
  { label: "Credit documents received", state: "current" as const },
  { label: "Ready for credit review", state: "todo" as const },
  { label: "Credit decision complete", state: "blocked" as const, note: "Declined" },
];

function DetailPageBlocks() {
  const [filter, setFilter] = useState("all");
  return (
    <Section
      id="detail-page"
      title="Detail page"
      intro="A record's own page (Command Center Case Details): the panels and rows of its sections, and the overview blocks of its body (Figma UI - case details, 197:32698)."
    >
      <Example label="DetailLayout · SideNav · SideNavTitle · SideNavSection · SideNavAnchor with the rail glyphs (SideNavLink is the same item as a router link) · OpenInNewIcon">
        <DetailLayout
          nav={
            <SideNav
              label="Case sections"
              header={<SideNavTitle title="Lakeshore Orthopedics" eyebrow="Case OB-10388" />}
            >
              <SideNavSection label="Case">
                <SideNavAnchor href="#detail-page" icon={HomeStorageGlyph} active count={2}>
                  Overview
                </SideNavAnchor>
                <SideNavAnchor href="#detail-page" icon={DataTableGlyph} count={1}>
                  Data verification
                </SideNavAnchor>
                <SideNavAnchor href="#detail-page" icon={DraftGlyph}>
                  Documents
                </SideNavAnchor>
                <SideNavAnchor href="#detail-page" icon={ListAltGlyph} count={3} urgent>
                  Tasks
                </SideNavAnchor>
                <SideNavAnchor href="#detail-page" icon={EventNoteGlyph}>
                  Activity
                </SideNavAnchor>
              </SideNavSection>
              <SideNavSection label="Functions">
                <SideNavAnchor href="#detail-page" meta="In review" tone="blue">
                  Credit & Underwriting
                </SideNavAnchor>
                <SideNavAnchor href="#detail-page" meta="Not ready" tone="gray">
                  GPO Enrollment
                </SideNavAnchor>
              </SideNavSection>
            </SideNav>
          }
        >
          <div className="p-6">
            <TextAnchor
              href="https://example.com"
              newTab
              className="inline-flex items-center gap-1"
            >
              OPP-10388
              <OpenInNewIcon size={16} />
            </TextAnchor>
          </div>
        </DetailLayout>
      </Example>
      <Example label="Panel · PanelCard · PanelHeading · PanelText · DetailList / DetailRow · StatusDot">
        <Panel title="Review & release" count={2} description="A titled section on the tint.">
          <PanelHeading>Issues to review</PanelHeading>
          <PanelText>Supporting text under a sub-heading.</PanelText>
          <PanelCard>
            <PanelHeading size="sm">Configuration</PanelHeading>
            <DetailList>
              <DetailRow label="Target go-live" note="In 25 days">
                Jan 1, 2027
              </DetailRow>
              <DetailRow label="Created">Nov 30, 2026</DetailRow>
            </DetailList>
            <div className="mt-3 flex items-center gap-3">
              {(["blue", "amber", "red", "teal", "gray"] as const).map((tone) => (
                <StatusDot key={tone} tone={tone} />
              ))}
            </div>
          </PanelCard>
        </Panel>
      </Example>
      <Example label="StepList (plain, and connected for milestones)">
        <div className="grid gap-8 sm:grid-cols-2">
          <StepList labels={GALLERY_STEPS} steps={GALLERY_MILESTONES} />
          <StepList connected labels={GALLERY_STEPS} steps={GALLERY_MILESTONES} />
        </div>
      </Example>
      <Example label="PageSections · PageSection · action items (SegmentedControl filter, Alert live=false)">
        <PageSections>
          <PageSection title="Action items" description="Here's what's happening right now.">
            <SegmentedControl
              label="Show action items"
              options={["all", "critical", "success", "warning", "paused"].map((value) => ({
                value,
                label: value[0]!.toUpperCase() + value.slice(1),
              }))}
              value={filter}
              onChange={setFilter}
              className="w-full"
            />
            <Alert
              type="error"
              size="l"
              live={false}
              title="Federal tax ID & EIN failed validation"
              actions={
                <Button variant="tertiary" compact>
                  Review
                </Button>
              }
              actionsAlign="end"
            >
              The EIN on the W-9 does not match the application.
            </Alert>
            <Alert type="paused" size="l" live={false} title="Waiting on customer">
              Customer side · 2 days
            </Alert>
          </PageSection>
          <PageSection title="At a glance">
            <Carousel
              label="At a glance"
              labels={{ previous: "Previous tiles", next: "Next tiles" }}
            >
              <GlanceTile
                fit
                title="Customer team"
                footer={
                  <TileFooter>
                    <TextButton chevron="right">View full contact list</TextButton>
                  </TileFooter>
                }
              >
                <div className="flex flex-col gap-4">
                  <TilePerson name="Dr. Amit Patel" title="Physician owner" />
                  <TileDivider className="mt-1" />
                  <TileState label="Active" detail="Signed in 2 days ago" />
                  <TileDivider />
                  <TileContacts>
                    <TileContact
                      href="tel:123-456-7890"
                      icon={<CallIcon size={16} />}
                      label="Call Dr. Amit Patel"
                    >
                      123-456-7890
                    </TileContact>
                    <TileContact
                      href="mailto:drpatel@example.com"
                      icon={<MailIcon size={16} />}
                      label="Email Dr. Amit Patel"
                    >
                      drpatel@example.com
                    </TileContact>
                  </TileContacts>
                </div>
              </GlanceTile>
              <GlanceTile title="Recent activity">
                <TileEntries>
                  <TileEntry who="Tiffany Ritz" when="Dec 6, 7:59 AM">
                    Rejected the bank reference letter. Customer notified.
                  </TileEntry>
                  <TileEntry who="System" when="Dec 5, 9:00 AM">
                    Invitation sent to customer
                  </TileEntry>
                </TileEntries>
              </GlanceTile>
              <GlanceTile
                title="Dates & SLA"
                aside={<StatusBadge tone="on_track">On Track</StatusBadge>}
              >
                <dl className="m-0 grid grid-cols-2 gap-x-4">
                  <TileFact label="Target go-live" note="In 25 days">
                    Jan 1, 2027
                  </TileFact>
                  <TileFact label="Created">Nov 30, 2026</TileFact>
                </dl>
              </GlanceTile>
              <GlanceTile title="Salesforce records">
                <TileRows>
                  <TileRow label="Opportunity">
                    <TileRecordLink href="https://example.com">OPP-10388</TileRecordLink>
                  </TileRow>
                  <TileRow label="Project">PRJ-10388</TileRow>
                  <TileRow label="Underwriting case" muted>
                    Not created
                  </TileRow>
                </TileRows>
              </GlanceTile>
              <GlanceTile title="A fifth tile">
                <TileText>More tiles than fit: the track and arrows appear.</TileText>
              </GlanceTile>
            </Carousel>
          </PageSection>
          <PageSection title="Progress by function" description="ProgressCard · ProgressCircle">
            <ul className="m-0 grid list-none grid-cols-1 gap-x-6 gap-y-5 p-0 sm:grid-cols-3">
              <ProgressCard
                label="Customer Response"
                percent={88}
                tone="on_track"
                status={<StatusBadge tone="on_track">On Track</StatusBadge>}
                statusLabel="On Track"
              />
              <ProgressCard
                label="Credit & Underwriting"
                percent={36}
                tone="at_risk"
                status={<StatusBadge tone="at_risk">At Risk</StatusBadge>}
                statusLabel="At Risk"
                note="Awaiting credit decision"
              />
              <ProgressCard
                label="MDM & Identity"
                percent={88}
                tone="overdue"
                status={<StatusBadge tone="overdue">Overdue</StatusBadge>}
                statusLabel="Overdue"
              />
            </ul>
            <ProgressCircle percent={50} tone="on_track" label="50%" />
          </PageSection>
          <PageSection title="Handoff readiness" description="Milestones · MilestoneColumn">
            <Milestones>
              <MilestoneColumn
                title="Credit"
                count="1 / 4"
                status={<Pill tone="blue">In progress</Pill>}
              >
                <StepList connected labels={GALLERY_STEPS} steps={GALLERY_MILESTONES} />
              </MilestoneColumn>
              <MilestoneColumn
                title="GPO enrollment"
                count="3 / 3"
                status={<Pill tone="teal">Complete</Pill>}
              >
                <StepList
                  connected
                  labels={GALLERY_STEPS}
                  steps={GALLERY_MILESTONES.slice(0, 3).map((m) => ({ ...m, state: "done" }))}
                />
              </MilestoneColumn>
              <MilestoneColumn
                title="MDM account setup"
                count="0 / 2"
                status={<Pill tone="gray">Not started</Pill>}
              >
                <StepList
                  connected
                  labels={GALLERY_STEPS}
                  steps={GALLERY_MILESTONES.slice(0, 2).map((m) => ({ ...m, state: "todo" }))}
                />
              </MilestoneColumn>
            </Milestones>
          </PageSection>
        </PageSections>
      </Example>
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
        <WorkQueue />
        <DetailPageBlocks />
      </main>
    </div>
  );
}

export default DesignSystemGallery;
