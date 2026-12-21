// Author: Mehzabeen Malik
//
// Overview blocks: the body of a record's page (Command Center Case Details, Figma "UI - case
// details", 197:32698). Titled sections straight on the page, one after another:
//
//   <PageSections>                       the sections, 56px apart
//     <PageSection title description>    H5 title, an optional line under it, then the content
//   <Carousel label>                     tiles in a row that scrolls sideways, with a track
//     <GlanceTile title aside footer>    and arrows under it; a 293x312 white tile
//       <TilePerson name title>          round initials, the person's part and their name
//       <TileFact label>                 a small grey label over its value
//       <TileRows> <TileRow label>       label on the left, value on the right, hairlines between
//       <TileEntries> <TileEntry>        dated entries: who and when, then what happened
//       <TileDivider /> <TileText>       a hairline; a line of grey text
//   <ProgressCard label percent tone>    a status badge and a progress circle; outline by status
//   <Milestones>                         one white card of columns
//     <MilestoneColumn title count>      a column: title, "1 / 3", a status, then its steps
//
// Values from the --page-section-*, --glance-tile-*, --carousel-*, --progress-card-* and
// --milestones-* tokens.

import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { IconButton } from "./Controls";
import { cx } from "./cx";
import { Initials } from "./DetailPage";
import { ArrowForwardGlyph } from "./glyphs";
import { OpenInNewIcon, type IconProps } from "./icons";
import { ProgressCircle, type SummaryTone } from "./Summary";
import { TextAnchor } from "./TextLink";

export function PageSections({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("gap-(--page-section-gap) flex min-w-0 flex-col", className)}>
      {children}
    </div>
  );
}

export interface PageSectionProps {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  id?: string;
  className?: string;
}

export function PageSection({ title, description, children, id, className }: PageSectionProps) {
  const headingId = useId();
  return (
    <section
      id={id}
      aria-labelledby={headingId}
      className={cx("flex min-w-0 flex-col gap-5", className)}
    >
      <div className="flex flex-col gap-1">
        <h2
          id={headingId}
          className="text-(--page-section-title-fg) m-0 text-xl font-medium leading-7"
        >
          {title}
        </h2>
        {description && (
          <p className="text-(--page-section-description-fg) m-0 text-base leading-6">
            {description}
          </p>
        )}
      </div>
      {children}
    </section>
  );
}

function BackGlyph(props: IconProps) {
  return <ArrowForwardGlyph {...props} className={cx("rotate-180", props.className)} />;
}

export interface CarouselProps {
  /** The row's name for screen readers, e.g. "At a glance". */
  label: string;
  /** The arrows' names. */
  labels: { previous: string; next: string };
  children: ReactNode;
  className?: string;
}

/** Tiles in one row. When they do not all fit, the row scrolls sideways (by touch, the keyboard
 * or the arrows) and a track under it shows where you are. */
export function Carousel({ label, labels, children, className }: CarouselProps) {
  const row = useRef<HTMLUListElement>(null);
  // How much of the row is on screen and where it starts, as fractions of its full width.
  const [view, setView] = useState({ size: 1, start: 0 });

  const measure = useCallback(() => {
    const el = row.current;
    if (!el || el.scrollWidth <= 0) return;
    setView({
      size: Math.min(1, el.clientWidth / el.scrollWidth),
      start: el.scrollLeft / el.scrollWidth,
    });
  }, []);

  useEffect(() => {
    measure();
    const el = row.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [measure, children]);

  const move = (direction: 1 | -1) => {
    const el = row.current;
    if (!el) return;
    const tile = el.firstElementChild?.getBoundingClientRect().width ?? el.clientWidth;
    const gap = Number.parseFloat(getComputedStyle(el).columnGap) || 0;
    el.scrollBy({ left: direction * (tile + gap), behavior: "smooth" });
  };

  const scrolls = view.size < 0.999;
  const atStart = view.start <= 0.001;
  const atEnd = view.start + view.size >= 0.999;
  return (
    <div className={cx("flex min-w-0 flex-col gap-6", className)}>
      <ul
        ref={row}
        aria-label={label}
        tabIndex={scrolls ? 0 : undefined}
        onScroll={measure}
        className="gap-(--carousel-gap) focus-visible:outline-(--control-focus-ring) m-0 flex snap-x list-none overflow-x-auto p-0 [scrollbar-width:none] focus-visible:outline-1 focus-visible:outline-offset-2 [&::-webkit-scrollbar]:hidden"
      >
        {children}
      </ul>
      {scrolls && (
        <div className="flex items-center justify-between gap-6">
          <div
            aria-hidden="true"
            className="bg-(--carousel-track-bg) relative h-1 min-w-0 flex-1 rounded-full"
          >
            <span
              className="bg-(--carousel-thumb-bg) absolute inset-y-0 rounded-full"
              style={{ left: `${view.start * 100}%`, width: `${view.size * 100}%` }}
            />
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <IconButton
              icon={BackGlyph}
              label={labels.previous}
              disabled={atStart}
              onClick={() => move(-1)}
            />
            <IconButton
              icon={ArrowForwardGlyph}
              label={labels.next}
              disabled={atEnd}
              onClick={() => move(1)}
            />
          </div>
        </div>
      )}
    </div>
  );
}

export interface GlanceTileProps {
  title: string;
  /** At the end of the title's line, e.g. a status badge. */
  aside?: ReactNode;
  /** Pinned to the bottom, e.g. a "View all" link. */
  footer?: ReactNode;
  /** The tile grows to show everything in it, and the row's other tiles grow with it. Without
   * it a tile is the row's height (312px at least) and clips what does not fit. */
  fit?: boolean;
  children: ReactNode;
}

/** One tile of a carousel: a list item. */
export function GlanceTile({ title, aside, footer, fit = false, children }: GlanceTileProps) {
  const headingId = useId();
  return (
    <li
      aria-labelledby={headingId}
      className="bg-(--glance-tile-bg) border-(--glance-tile-border) rounded-(--glance-tile-radius) w-(--glance-tile-width) min-h-(--glance-tile-min-height) flex shrink-0 snap-start flex-col gap-5 border-[0.5px] px-6 py-5"
    >
      <div className="flex min-h-7 items-center justify-between gap-2">
        <h3
          id={headingId}
          className="text-(--glance-tile-title-fg) m-0 text-xs font-medium uppercase leading-4 tracking-[1.5px]"
        >
          {title}
        </h3>
        {aside}
      </div>
      {/* A clipped tile's content asks for no height of its own (h-0), then fills what the row
          gives it; a fitted tile's content sets the row's height. */}
      <div className={cx("flex flex-1 flex-col", !fit && "h-0 min-h-0 overflow-hidden")}>
        {children}
      </div>
      {footer && <div className="shrink-0">{footer}</div>}
    </li>
  );
}

/** A small grey label over its value (inside a tile, in a `<dl>`). */
export function TileFact({
  label,
  children,
  note,
}: {
  label: string;
  children: ReactNode;
  note?: ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-(--glance-tile-label-fg) text-xs leading-4">{label}</dt>
      <dd className="text-(--glance-tile-value-fg) m-0 text-sm font-semibold leading-6">
        {children}
        {note && (
          <span className="text-(--glance-tile-label-fg) block text-xs font-normal leading-4">
            {note}
          </span>
        )}
      </dd>
    </div>
  );
}

/** A hairline across a tile. */
export function TileDivider({ className }: { className?: string }) {
  return (
    <hr
      className={cx("border-(--glance-tile-line) m-0 w-full border-0 border-t-[0.5px]", className)}
    />
  );
}

/** A line of grey text in a tile (S 12/16): a note, or "nothing yet". */
export function TileText({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cx("text-(--glance-tile-label-fg) m-0 text-xs leading-4", className)}>
      {children}
    </p>
  );
}

/** A person at the top of a tile: round initials on Navy, their part over their name. */
export function TilePerson({ name, title }: { name: string; title?: string | null }) {
  return (
    <div className="flex items-center gap-3">
      <Initials name={name} tone="strong" />
      <div className="min-w-0">
        {title && <TileText>{title}</TileText>}
        <p className="text-(--glance-tile-value-fg) m-0 truncate text-sm font-semibold leading-6">
          {name}
        </p>
      </div>
    </div>
  );
}

/** A state and what is known about it, on two lines: "Active" (S Medium, Navy) over "Signed in
 * 1 day ago" (S Regular, grey). */
export function TileState({ label, detail }: { label: string; detail?: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <p className="text-(--glance-tile-value-fg) m-0 text-xs font-medium leading-4">{label}</p>
      {detail && <TileText>{detail}</TileText>}
    </div>
  );
}

/** The ways to reach a person, one under the other (20px apart). */
export function TileContacts({ children }: { children: ReactNode }) {
  return <div className="flex flex-col items-start gap-5">{children}</div>;
}

/** One way to reach a person: a 16px icon (near-black) and the number or address as a link
 * (S Medium). `label` names the link for assistive technology ("Call Dr. Patel"). */
export function TileContact({
  href,
  icon,
  label,
  children,
}: {
  href: string;
  icon: ReactNode;
  label: string;
  children: ReactNode;
}) {
  return (
    <TextAnchor
      href={href}
      newTab={false}
      aria-label={label}
      className="inline-flex max-w-full items-start gap-1 text-xs font-medium leading-4"
    >
      <span aria-hidden="true" className="text-(--glance-tile-icon-fg) flex shrink-0">
        {icon}
      </span>
      <span className="truncate">{children}</span>
    </TextAnchor>
  );
}

/** The foot of a tile: a hairline, then its link ("View full contact list"). */
export function TileFooter({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-8">
      <TileDivider />
      {children}
    </div>
  );
}

/** Rows of label and value with a hairline between them. */
export function TileRows({ children }: { children: ReactNode }) {
  return (
    <dl className="divide-(--glance-tile-line) m-0 flex flex-col divide-y-[0.5px] text-xs leading-4 [&>*:first-child]:pt-0">
      {children}
    </dl>
  );
}

/** One row: `muted` greys the value ("Not created"). */
export function TileRow({
  label,
  muted = false,
  children,
}: {
  label: string;
  muted?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3.5">
      <dt className="text-(--glance-tile-label-fg)">{label}</dt>
      <dd
        className={cx(
          "m-0 min-w-0 text-right font-medium",
          muted ? "text-(--glance-tile-label-fg)" : "text-(--glance-tile-value-fg)",
        )}
      >
        {children}
      </dd>
    </div>
  );
}

/** A row's value as a link to the record in another system: the number (S Medium, Link Blue)
 * and the 16px "open in new" icon. Opens in a new tab, and says so to assistive technology.
 * Only an https address becomes a link. */
export function TileRecordLink({ href, children }: { href: string; children: ReactNode }) {
  // The address comes from another system: anything but a secure web address is shown as text.
  if (!/^https:\/\//i.test(href)) return <>{children}</>;
  return (
    <TextAnchor href={href} newTab className="inline-flex items-start gap-1 font-medium">
      {children}
      <OpenInNewIcon size={16} className="shrink-0" />
    </TextAnchor>
  );
}

/** Dated entries, newest first, with a hairline between them. */
export function TileEntries({ children }: { children: ReactNode }) {
  return (
    <ol className="divide-(--glance-tile-line) text-(--glance-tile-value-fg) m-0 flex list-none flex-col divide-y-[0.5px] p-0 text-xs leading-4 [&>*:first-child]:pt-0">
      {children}
    </ol>
  );
}

/** One entry: who (Semibold) and when on a line, then what happened (three lines at most). */
export function TileEntry({
  who,
  when,
  children,
}: {
  who: string;
  when: string;
  children: ReactNode;
}) {
  return (
    <li className="flex flex-col gap-3 py-4">
      <p className="m-0 flex items-start justify-between gap-2">
        <span className="min-w-0 truncate font-semibold">{who}</span>
        <span className="shrink-0">{when}</span>
      </p>
      <p className="m-0 line-clamp-3">{children}</p>
    </li>
  );
}

const CARD_BORDER: Record<SummaryTone, string> = {
  on_track: "border-(--progress-card-on-track-border)",
  at_risk: "border-(--progress-card-at-risk-border)",
  overdue: "border-(--progress-card-overdue-border)",
};

export interface ProgressCardProps {
  label: string;
  /** 0 to 100. */
  percent: number;
  tone: SummaryTone;
  /** The status, e.g. a `<StatusBadge>`. */
  status: ReactNode;
  /** The status in words, for the ring's name ("At Risk"). */
  statusLabel: string;
  /** Why it has that status: read after the name by screen readers, and a tooltip. */
  note?: string | null;
}

/** One function's progress: its name over a status badge, beside a progress circle. A list
 * item. */
export function ProgressCard({
  label,
  percent,
  tone,
  status,
  statusLabel,
  note,
}: ProgressCardProps) {
  const pct = Math.max(0, Math.min(100, Math.round(percent)));
  return (
    <li
      data-tone={tone}
      title={note ?? undefined}
      className={cx(
        "bg-(--progress-card-bg) rounded-(--progress-card-radius) flex min-w-0 items-start gap-2 border-[0.5px] p-4",
        CARD_BORDER[tone],
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col items-start justify-between gap-2 self-stretch">
        <span className="text-(--progress-card-label-fg) text-sm leading-6">{label}</span>
        {status}
        {note && <span className="sr-only">{note}</span>}
      </div>
      <ProgressCircle percent={pct} tone={tone} label={`${label}: ${pct}%, ${statusLabel}`} />
    </li>
  );
}

/** One white card of milestone columns, a hairline between them. */
export function Milestones({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cx(
        "bg-(--milestones-bg) border-(--milestones-border) rounded-(--milestones-radius) divide-(--milestones-line) grid grid-cols-1 gap-y-6 divide-y border-[0.5px] p-5 md:auto-cols-fr md:grid-flow-col md:divide-x md:divide-y-0",
        "[&>*:first-child]:pl-0 [&>*:first-child]:pt-0 [&>*:last-child]:pr-0 [&>*]:pt-6 md:[&>*]:px-6 md:[&>*]:pt-0",
        className,
      )}
    >
      {children}
    </div>
  );
}

export interface MilestoneColumnProps {
  title: string;
  /** How far along, e.g. "1 / 3". */
  count?: string;
  /** The column's status, e.g. a `<Pill>`. */
  status?: ReactNode;
  /** The steps, e.g. `<StepList connected>`. */
  children: ReactNode;
}

export function MilestoneColumn({ title, count, status, children }: MilestoneColumnProps) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-6">
      <div className="flex w-full items-center justify-between gap-3">
        <h3 className="text-(--panel-title-fg) m-0 text-base font-medium leading-6">{title}</h3>
        {count && (
          <span className="text-(--milestones-count-fg) whitespace-nowrap text-sm leading-6">
            {count}
          </span>
        )}
      </div>
      {status}
      {children}
    </div>
  );
}
