// Author: Mehzabeen Malik
//
// Dashboard hero (Figma "UI – Dashboard", Hero 2237:36072): the McKesson Blue band at the top of
// a dashboard with 40px bottom corners and two Link Blue circles, its summary cards and the
// banner under them. Every number in a card leads to the cases behind it, so the rows are
// buttons. Values from the --hero-* tokens; the circles are the Figma files.
//
//   <HeroPanel>                     the band (welcome line, date, cards, banner go inside)
//   <HeroTitle>                     the welcome line (32/44 Medium)
//   <HeroText tone>                 the line under it (Off Blue, 16/24) or the date (14/24)
//   <HeroCardSkeleton />            a summary card that is loading
//   <HeroCard title info footer>    one summary card: eyebrow at the top, footer at the bottom
//     <HeroMetric value />          a big number (65/70)
//     <HeroStatusRow />             Case Breakdown: a Status Badge with its count and an arrow
//     <HeroCountRow />              Needs Action / Case Assignment: a label, its count, an arrow
//     <HeroBarRow />                Risk Tracker: "Credit ▬▬ 4 of 12 at risk", a button
//   <HeroBanner />                  "Emerging trend: …" with a link

import circlesLarge from "@mckesson/design-tokens/icons/hero-circles-large.svg";
import circlesSmall from "@mckesson/design-tokens/icons/hero-circles-small.svg";
import type { ReactNode } from "react";
import { CountTag, StatusBadge, type StatusTone } from "./Badges";
import { IconButton } from "./Controls";
import { Skeleton } from "./EmptyState";
import { Toggletip } from "./Toggletip";
import { cx } from "./cx";
import { ArrowForwardGlyph, ArrowRightGlyph } from "./glyphs";

export function HeroPanel({
  children,
  label,
  className,
}: {
  children: ReactNode;
  label: string;
  className?: string;
}) {
  return (
    <section
      aria-label={label}
      className={cx(
        "bg-(--hero-bg) text-(--hero-fg) rounded-b-(--hero-radius) px-(--cc-page-gutter) relative isolate overflow-hidden pb-10 pt-10",
        className,
      )}
    >
      {/* BG circles (2237:36073 / 2237:36074): 400px top right, 800px bottom left, each drawn
          in a box 45.45% larger on every side, as in Figma. */}
      <span
        aria-hidden="true"
        className="pointer-events-none absolute -right-[203px] -top-[200px] -z-10 size-[400px]"
      >
        <img src={circlesSmall} alt="" className="absolute inset-[-45.45%] block max-w-none" />
      </span>
      <span
        aria-hidden="true"
        className="pointer-events-none absolute -left-[320px] top-[146px] -z-10 size-[800px]"
      >
        <img src={circlesLarge} alt="" className="absolute inset-[-45.45%] block max-w-none" />
      </span>
      {children}
    </section>
  );
}

export function HeroTitle({ children }: { children: ReactNode }) {
  return <h1 className="m-0 text-[2rem] font-medium leading-[2.75rem]">{children}</h1>;
}

/** "sub": the sentence under the welcome line. "date": today's date at the end of the band. */
export function HeroText({ children, tone }: { children: ReactNode; tone: "sub" | "date" }) {
  return tone === "sub" ? (
    <p className="text-(--hero-muted-fg) m-0 text-base leading-6">{children}</p>
  ) : (
    <span className="text-(--hero-date-fg) text-sm leading-6">{children}</span>
  );
}

/** The placeholder for a summary card while the dashboard loads. */
export function HeroCardSkeleton() {
  return (
    <Skeleton
      tone="onDark"
      className="min-h-(--hero-card-min-height) rounded-(--hero-card-radius)"
    />
  );
}

export interface HeroCardProps {
  title: string;
  info?: string;
  footer?: ReactNode;
  children: ReactNode;
}

export function HeroCard({ title, info, footer, children }: HeroCardProps) {
  return (
    <div className="bg-(--hero-card-bg) border-(--hero-card-border) rounded-(--hero-card-radius) min-h-(--hero-card-min-height) text-(--hero-muted-fg) flex flex-col justify-between gap-6 border-[0.25px] px-6 pb-4 pt-5">
      <div className="flex flex-col gap-6">
        <div className="type-eyebrow-s flex items-center gap-2 tracking-[1.5px]">
          <span>{title}</span>
          {info && <Toggletip tone="onDark" text={info} label={`About ${title}`} />}
        </div>
        <div className="flex flex-col gap-3">{children}</div>
      </div>
      {footer && <div className="text-sm leading-6">{footer}</div>}
    </div>
  );
}

/** A big number (Figma Desktop/H1: 65/70 Medium, Light Blue · 40), 48px under the title. */
export function HeroMetric({ value }: { value: ReactNode }) {
  return (
    <p className="text-(--hero-accent-fg) m-0 mt-6 text-[clamp(2.5rem,4.6vw,4.0625rem)] font-medium leading-[1.077]">
      {value}
    </p>
  );
}

export interface HeroStatusRowProps {
  tone: StatusTone;
  label: string;
  count: number;
  /** Show the cases behind this row. Without it, the row is information only. */
  onSelect?: () => void;
}

export function HeroStatusRow({ tone, label, count, onSelect }: HeroStatusRowProps) {
  return (
    <div className="flex items-center justify-between gap-3">
      <StatusBadge tone={tone} count={count} wide>
        {label}
      </StatusBadge>
      {onSelect && (
        <IconButton
          shape="onDark"
          icon={ArrowForwardGlyph}
          label={`Show ${count} ${label}`}
          onClick={onSelect}
        />
      )}
    </div>
  );
}

export interface HeroCountRowProps {
  label: string;
  count: number;
  /** Show the cases behind this row. Without it, the row is information only. */
  onSelect?: () => void;
}

/** A plain label with its count and an arrow (Figma Heros for users, 2362:17743): "Unassigned 1",
 * "Ready for Review 3". 28px high like a Status Badge row, so the two kinds of card line up. */
export function HeroCountRow({ label, count, onSelect }: HeroCountRowProps) {
  return (
    <div className="flex min-h-7 items-center justify-between gap-3">
      <span className="text-(--hero-label-fg) inline-flex items-center gap-2 text-xs font-medium leading-4">
        {label}
        <CountTag active>{count}</CountTag>
      </span>
      {onSelect && (
        <IconButton
          shape="onDark"
          icon={ArrowForwardGlyph}
          label={`Show ${count} ${label}`}
          onClick={onSelect}
        />
      )}
    </div>
  );
}

export interface HeroBarRowProps {
  label: string;
  /** 0 to 100: the bar's fill. */
  percent: number;
  /** The bold number, e.g. "4 of 12". */
  value: string;
  /** The words after it, e.g. "at risk". */
  suffix: string;
  onSelect?: () => void;
}

export function HeroBarRow({ label, percent, value, suffix, onSelect }: HeroBarRowProps) {
  const body = (
    <>
      <span className="w-11 shrink-0 text-left">{label}</span>
      <span className="bg-(--hero-bar-track) relative h-1.5 w-16 shrink-0 rounded-full">
        <span
          className="bg-(--hero-bar-fill) absolute inset-y-0 left-0 rounded-full"
          style={{ width: `${percent ? Math.max(6, percent) : 0}%` }}
        />
      </span>
      <span className="text-left">
        <b className="text-(--hero-accent-fg) font-semibold">{value}</b> {suffix}
      </span>
    </>
  );
  const cls = "flex items-center gap-3.5 text-sm leading-6";
  return onSelect ? (
    <button
      type="button"
      onClick={onSelect}
      aria-label={`Show cases with ${label}: ${value} ${suffix}`}
      className={cx(
        cls,
        "cursor-pointer rounded-md hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
      )}
    >
      {body}
    </button>
  ) : (
    <div className={cls}>{body}</div>
  );
}

export interface HeroBannerProps {
  strong: string;
  text?: string;
  /** e.g. "View Accounts": shows the cases behind the message. */
  action?: { label: string; onClick: () => void };
}

export function HeroBanner({ strong, text, action }: HeroBannerProps) {
  return (
    <div className="bg-(--hero-banner-bg) border-(--hero-banner-border) text-(--hero-banner-fg) rounded-(--hero-card-radius) mt-6 flex min-h-16 flex-wrap items-center justify-between gap-6 border-[0.25px] px-6 py-5">
      <p className="m-0 text-base leading-6">
        <b className="font-semibold">{strong}</b>
        {text && <> {text}</>}
      </p>
      {action && (
        <button
          type="button"
          onClick={action.onClick}
          className="inline-flex shrink-0 cursor-pointer items-center gap-1 text-sm font-medium leading-6 text-white hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
        >
          {action.label}
          <ArrowRightGlyph />
        </button>
      )}
    </div>
  );
}
