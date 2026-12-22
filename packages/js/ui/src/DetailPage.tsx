// Author: Mehzabeen Malik
//
// Detail page: the parts of a record's own page (Command Center Case Details, Figma "McKesson
// Wireframes" V1 Left Rail, 1623:2526).
//
//   <DetailLayout nav={<SideNav …>}>     the left rail beside the page's content
//   <SideNav label header>               the tinted rail: a header (back link, the record's
//     <SideNavSection label>             name and state), then groups of links
//       <SideNavLink to … active count>  a router link; `meta` adds a status line with a dot
//   <SideNavAccordion title>             a section of the rail's header that folds away
//     <SideNavPerson label name>         one person: square initials, their part, their name
//   <Panel title count description>      a titled section on the tint
//     <PanelCard>                        a white 12px card inside a panel
//     <PanelHeading> <PanelText>         a sub-heading and a line of supporting text
//     <StepList steps>                   milestones: done, the next one, to do, blocked
//     <DetailList> <DetailRow label>     label on the left, value (and a note) on the right
//   <Initials name />                    a person without a photo (round, or a 40px square)
//   <StatusDot tone />                   an 8px status dot
//
// Values from the --side-nav-*, --panel-*, --status-* and --initials-* tokens.

import { createLink } from "@tanstack/react-router";
import {
  useId,
  useState,
  type ComponentPropsWithRef,
  type ComponentType,
  type ReactNode,
  type Ref,
} from "react";
import { CountTag, NumberBadge } from "./Badges";
import { cx } from "./cx";
import { ChevronDownGlyph } from "./glyphs";
import { CircleIcon, ScheduleIcon, TaskAltIcon, WarningIcon, type IconProps } from "./icons";
import type { PillTone } from "./Pill";

const FOCUS =
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-(--link-focus-ring) focus-visible:outline-offset-2";

const TONE_BG: Record<PillTone, string> = {
  blue: "bg-(--status-blue)",
  amber: "bg-(--status-amber)",
  red: "bg-(--status-red)",
  teal: "bg-(--status-teal)",
  gray: "bg-(--status-gray)",
};

/** An 8px dot in a status colour. Decorative: the text next to it says the status. */
export function StatusDot({ tone, className }: { tone: PillTone; className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-tone={tone}
      className={cx("inline-block size-2 shrink-0 rounded-full", TONE_BG[tone], className)}
    />
  );
}

/** The rail beside the content. Below `lg` they stack and the page scrolls. From `lg` they sit
 * side by side and, inside a page that fills the window (`AppPage fill`), the rail stays put
 * while the content scrolls on its own. `contentRef`: the scrolling content, to send it back to
 * the top. */
export function DetailLayout({
  nav,
  children,
  className,
  contentRef,
}: {
  nav: ReactNode;
  children: ReactNode;
  className?: string;
  contentRef?: Ref<HTMLDivElement>;
}) {
  return (
    <div className={cx("flex flex-1 flex-col lg:min-h-0 lg:flex-row", className)}>
      {nav}
      <div ref={contentRef} className="min-w-0 flex-1 lg:overflow-y-auto">
        {children}
      </div>
    </div>
  );
}

export interface SideNavProps {
  /** The navigation's name for screen readers, e.g. "Case sections". */
  label: string;
  /** Above the links: the way back, the record's name and its state. */
  header?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** The left rail (Figma "UI – case details" 200:36475): Blue · 10 with a 0.5px edge, its content
 * 80px in (under the header's logo) from `lg`. The header and the navigation are 40px apart;
 * the navigation's blocks 20px. Taller than the window, it scrolls on its own. */
export function SideNav({ label, header, children, className }: SideNavProps) {
  return (
    <aside
      className={cx(
        "bg-(--side-nav-bg) border-(--side-nav-border) lg:w-(--side-nav-width) lg:pl-(--side-nav-padding-start) lg:pr-(--side-nav-padding-end) flex shrink-0 flex-col gap-10 px-6 py-6 lg:overflow-y-auto lg:border-r-[0.5px]",
        className,
      )}
    >
      {header}
      <nav aria-label={label} className="flex flex-col gap-5">
        {children}
      </nav>
    </aside>
  );
}

/** The record the rail is for: its name (H4 24/32 Medium, the page's h1) over an Eyebrow · Small
 * line ("CASE OB-10388"). */
export function SideNavTitle({ title, eyebrow }: { title: string; eyebrow?: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="text-(--side-nav-title-fg) m-0 text-2xl font-medium leading-8">{title}</h1>
      {eyebrow && <p className="type-eyebrow-s text-(--side-nav-eyebrow-fg) m-0">{eyebrow}</p>}
    </div>
  );
}

/** A list of the rail's links, 2px apart. `label` names the list for assistive technology; it
 * is not drawn (the links speak for themselves). */
export function SideNavSection({ label, children }: { label: string; children: ReactNode }) {
  return (
    <ul aria-label={label} className="m-0 flex list-none flex-col gap-0.5 p-0">
      {children}
    </ul>
  );
}

export interface SideNavAccordionProps {
  title: string;
  /** Open when the page loads (the default). The person's choice then stays while they are on it. */
  defaultOpen?: boolean;
  /** Under the rows, inside the fold: a link to more ("View all contacts"). */
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
}

/**
 * A section of the rail that folds away (Figma "Owners & Contacts" and "Functions", 200:36489): a
 * 0.5px rule above and below, an Eyebrow · Small title with a 20px chevron, then its rows 20px
 * apart. The title is a button with aria-expanded and aria-controls (WAI-ARIA accordion).
 */
export function SideNavAccordion({
  title,
  defaultOpen = true,
  footer,
  children,
  className,
}: SideNavAccordionProps) {
  const [open, setOpen] = useState(defaultOpen);
  const panelId = useId();
  const headingId = useId();
  return (
    <section
      className={cx(
        "border-(--side-nav-divider) flex flex-col gap-4 border-y-[0.5px] py-4",
        className,
      )}
    >
      <h2 id={headingId} className="m-0">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((o) => !o)}
          className={cx(
            "type-eyebrow-s text-(--side-nav-accordion-title-fg) flex w-full cursor-pointer items-center justify-between gap-3 rounded-sm text-left",
            FOCUS,
          )}
        >
          {title}
          <ChevronDownGlyph
            size={20}
            className={cx(
              "text-(--side-nav-accordion-toggle-fg) shrink-0 transition-transform",
              open && "rotate-180",
            )}
          />
        </button>
      </h2>
      <div id={panelId} hidden={!open} className="flex flex-col items-start gap-5">
        <ul aria-labelledby={headingId} className="m-0 flex w-full list-none flex-col gap-5 p-0">
          {children}
        </ul>
        {footer}
      </div>
    </section>
  );
}

export interface SideNavPersonProps {
  /** Their part in the record: "Owner", "Sales rep", "Primary contact". */
  label: string;
  /** Their name, or what stands for it when there is nobody ("No owner"). */
  name: string;
  /** Nobody holds this part yet: the circle stays empty. */
  vacant?: boolean;
  /** The person the record belongs to: white initials on Navy. */
  strong?: boolean;
  /** Next to the name: a "You" tag. */
  after?: ReactNode;
}

/** One person in a `SideNavAccordion`: 40px round initials, the label over their name. */
export function SideNavPerson({ label, name, vacant, strong, after }: SideNavPersonProps) {
  return (
    <li className="flex items-center gap-[11px]">
      <Initials name={vacant ? "" : name} size="lg" tone={strong ? "strong" : "default"} />
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="text-(--side-nav-person-label-fg) type-body-s whitespace-nowrap">
          {label}
        </span>
        <span className="text-(--side-nav-person-name-fg) flex flex-wrap items-center gap-x-2 text-sm font-medium leading-6">
          <span className="min-w-0 break-words">{name}</span>
          {after}
        </span>
      </div>
    </li>
  );
}

export interface SideNavAnchorProps extends ComponentPropsWithRef<"a"> {
  /** The page this link is for is the one on screen. */
  active?: boolean;
  /** A 16px icon before the label, in the label's colour. */
  icon?: ComponentType<IconProps>;
  /** A count next to the label: things waiting in that section. */
  count?: number;
  /** The count is of failing or overdue things. */
  urgent?: boolean;
  /** A status line under the label, with a dot in `tone`. */
  meta?: string;
  tone?: PillTone;
}

/** One link of the rail: 40px tall with 8px corners, a 16px icon, the label (M Regular; Link
 * Blue Semibold on white for the page on screen) and a count in a Number Badge at the end. */
export function SideNavAnchor({
  active = false,
  icon: Icon,
  count,
  urgent,
  meta,
  tone = "gray",
  className,
  children,
  ...rest
}: SideNavAnchorProps) {
  return (
    <li>
      <a
        className={cx(
          "rounded-(--side-nav-item-radius) hover:bg-(--side-nav-item-hover-bg) flex min-h-10 flex-col justify-center gap-0.5 px-2 py-0.5 text-sm leading-6 no-underline",
          FOCUS,
          active
            ? "bg-(--side-nav-item-active-bg) text-(--side-nav-item-active-fg) font-semibold"
            : "text-(--side-nav-item-fg) font-normal",
          className,
        )}
        {...rest}
        // After the spread: a router link marks every link to this page as current, whatever
        // its search; here the caller says which section is on screen.
        aria-current={active ? "page" : undefined}
      >
        <span className="flex items-center justify-between gap-2">
          <span className="flex min-w-0 items-center gap-1">
            {Icon && <Icon size={16} />}
            <span className="min-w-0">{children}</span>
          </span>
          {count !== undefined &&
            count > 0 &&
            (urgent ? (
              <CountTag urgent>{count}</CountTag>
            ) : (
              <NumberBadge variant="blue">{count}</NumberBadge>
            ))}
        </span>
        {meta && (
          <span className="text-(--side-nav-item-meta-fg) flex items-center gap-1.5 pb-1.5 text-xs font-normal leading-4">
            <StatusDot tone={tone} />
            {meta}
          </span>
        )}
      </a>
    </li>
  );
}

/** A TanStack Router link in the side navigation: `<SideNavLink to=… search=… active />`. */
export const SideNavLink = createLink(SideNavAnchor);

export interface PanelProps {
  title: string;
  /** A count next to the title. */
  count?: number;
  description?: ReactNode;
  children: ReactNode;
  id?: string;
  className?: string;
}

export function Panel({ title, count, description, children, id, className }: PanelProps) {
  const headingId = useId();
  return (
    <section
      id={id}
      aria-labelledby={headingId}
      className={cx("bg-(--panel-bg) rounded-(--panel-radius) flex flex-col gap-4 p-6", className)}
    >
      <div className="flex flex-col gap-2">
        <div className="flex items-center gap-3">
          <h2
            id={headingId}
            className="text-(--panel-title-fg) m-0 text-lg font-semibold leading-6"
          >
            {title}
          </h2>
          {count !== undefined && count > 0 && <CountTag>{count}</CountTag>}
        </div>
        {description && (
          <p className="text-(--panel-description-fg) m-0 text-sm leading-[21px]">{description}</p>
        )}
      </div>
      {children}
    </section>
  );
}

export function PanelCard({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("bg-(--panel-card-bg) rounded-(--panel-card-radius) p-4", className)}>
      {children}
    </div>
  );
}

/** A sub-heading inside a panel or a drawer (L 16/24 Semibold; `size="sm"`: M 14/20). */
export function PanelHeading({
  children,
  size = "md",
  className,
}: {
  children: ReactNode;
  size?: "sm" | "md";
  className?: string;
}) {
  return (
    <h3
      className={cx(
        "text-(--panel-title-fg) m-0 font-semibold",
        size === "sm" ? "text-sm leading-5" : "text-base leading-6",
        className,
      )}
    >
      {children}
    </h3>
  );
}

/** A line of supporting text inside a panel or a drawer (M 14/21, muted). */
export function PanelText({
  children,
  className,
  id,
}: {
  children: ReactNode;
  className?: string;
  /** For `aria-describedby`: the text explains a control. */
  id?: string;
}) {
  return (
    <p
      id={id}
      className={cx("text-(--panel-description-fg) m-0 text-sm leading-[21px]", className)}
    >
      {children}
    </p>
  );
}

export type StepState = "done" | "current" | "todo" | "blocked";

export interface StepItem {
  label: string;
  state: StepState;
  note?: string | null;
}

const STEP: Record<StepState, { Icon: ComponentType<IconProps>; icon: string; text: string }> = {
  done: {
    Icon: TaskAltIcon,
    icon: "text-(--status-teal)",
    text: "text-(--panel-title-fg) font-normal",
  },
  current: {
    Icon: ScheduleIcon,
    icon: "text-(--side-nav-item-active-fg)",
    text: "text-(--panel-title-fg) font-semibold",
  },
  todo: {
    Icon: CircleIcon,
    icon: "text-(--status-gray)",
    text: "text-(--panel-description-fg) font-normal",
  },
  blocked: {
    Icon: WarningIcon,
    icon: "text-(--status-red)",
    text: "text-(--panel-title-fg) font-semibold",
  },
};

// The connected list's line and icon colours (Figma "UI - case details", 185:30366).
const STEP_LINE: Record<StepState, string> = {
  done: "bg-(--step-done)",
  current: "bg-(--step-current)",
  todo: "bg-(--step-todo)",
  blocked: "bg-(--step-blocked)",
};
const STEP_ICON: Record<StepState, string> = {
  done: "text-(--step-done)",
  current: "text-(--step-current)",
  todo: "text-(--step-todo)",
  blocked: "text-(--step-blocked)",
};

export interface StepListProps {
  /** Join the steps with a line, each piece in the colour of the step above it. */
  connected?: boolean;
  steps: StepItem[];
  /** What each state is called, for screen readers and the "· Next" mark. */
  labels: Record<StepState, string>;
  className?: string;
}

/** Milestones in order. The next one carries a visible "· Next"; the others say their state to
 * screen readers only (the icon shows it). */
export function StepList({ steps, labels, connected = false, className }: StepListProps) {
  if (connected)
    return (
      <ol className={cx("m-0 flex list-none flex-col p-0", className)}>
        {steps.map((step, n) => {
          const { Icon } = STEP[step.state];
          const last = n === steps.length - 1;
          const todo = step.state === "todo";
          return (
            <li key={step.label} data-state={step.state} className="flex items-stretch gap-2.5">
              <span className="flex w-4 shrink-0 flex-col items-center gap-[5px] pt-1">
                <Icon size={16} className={cx("shrink-0", STEP_ICON[step.state])} />
                {!last && (
                  <span className={cx("w-px flex-1 rounded-full", STEP_LINE[step.state])} />
                )}
              </span>
              <span className={cx("min-w-0", !last && "pb-4")}>
                <span
                  className={cx(
                    "block text-sm leading-6",
                    todo
                      ? "text-(--step-todo-fg) font-normal"
                      : "text-(--panel-title-fg) font-medium",
                  )}
                >
                  {step.label}
                  {step.state === "current" ? (
                    <span className="text-(--side-nav-item-active-fg) text-xs font-medium">
                      {" "}
                      · {labels.current}
                    </span>
                  ) : (
                    <span className="sr-only">, {labels[step.state]}</span>
                  )}
                </span>
                {step.note && (
                  <span className="text-(--step-todo-fg) block text-xs leading-4">{step.note}</span>
                )}
              </span>
            </li>
          );
        })}
      </ol>
    );
  return (
    <ol className={cx("m-0 flex list-none flex-col gap-4 p-0", className)}>
      {steps.map((step) => {
        const { Icon, icon, text } = STEP[step.state];
        return (
          <li key={step.label} data-state={step.state} className="flex items-start gap-2.5">
            <Icon size={16} className={cx("mt-0.5 shrink-0", icon)} />
            <span className="min-w-0">
              <span className={cx("block text-sm leading-5", text)}>
                {step.label}
                {step.state === "current" ? (
                  <span className="text-(--side-nav-item-active-fg) text-xs font-medium">
                    {" "}
                    · {labels.current}
                  </span>
                ) : (
                  <span className="sr-only">, {labels[step.state]}</span>
                )}
              </span>
              {step.note && (
                <span className="text-(--panel-description-fg) block text-xs leading-4">
                  {step.note}
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** Rows of label and value with a hairline between them (inside a PanelCard). */
export function DetailList({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <dl
      className={cx(
        "divide-(--panel-line) m-0 flex flex-col divide-y [&>*:first-child]:pt-0 [&>*:last-child]:pb-0",
        className,
      )}
    >
      {children}
    </dl>
  );
}

export interface DetailRowProps {
  label: string;
  children: ReactNode;
  /** A smaller line under the value. */
  note?: ReactNode;
}

export function DetailRow({ label, children, note }: DetailRowProps) {
  return (
    <div className="flex items-start justify-between gap-4 py-3">
      <dt className="text-(--panel-description-fg) text-sm leading-5">{label}</dt>
      <dd className="text-(--panel-title-fg) m-0 flex min-w-0 flex-col items-end text-right text-sm font-semibold leading-5">
        {children}
        {note && (
          <span className="text-(--panel-description-fg) mt-1 text-xs font-normal leading-4">
            {note}
          </span>
        )}
      </dd>
    </div>
  );
}

/**
 * A person without a photo: their initials on Light Blue · 40 ("strong": white on Navy).
 * Round: 32px (`sm`), 36px (`md`, the default) or 40px (`lg`, the rail's people). Decorative; show
 * the name too.
 */
export function Initials({
  name,
  size = "md",
  tone = "default",
  className,
}: {
  name: string;
  size?: "sm" | "md" | "lg";
  tone?: "default" | "strong";
  className?: string;
}) {
  const letters = name
    .replace(/^(Dr|Mr|Mrs|Ms)\.?\s+/i, "")
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => part[0])
    .filter((c, i, all) => i === 0 || i === all.length - 1)
    .join("")
    .toUpperCase();
  return (
    <span
      aria-hidden="true"
      className={cx(
        "inline-flex shrink-0 items-center justify-center font-semibold",
        tone === "strong"
          ? "bg-(--initials-strong-bg) text-(--initials-strong-fg)"
          : "bg-(--initials-bg) text-(--initials-fg)",
        "rounded-full",
        size === "sm" ? "size-8 text-xs" : size === "lg" ? "size-10 text-xs" : "size-9 text-[13px]",
        className,
      )}
    >
      {letters}
    </span>
  );
}
