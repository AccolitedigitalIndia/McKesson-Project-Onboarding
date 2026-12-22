// Author: Mehzabeen Malik
//
// Badges from the design system file ("Client-McKesson.com-Design-System-2026"):
//   StatusBadge    Status Badge (7520:2148): On Track / At Risk / Overdue, optionally with a white
//                  Number Badge holding a count, and the data states Needs Review / Validated /
//                  Captured / Externally Sourced. 40px round, 0.5px border, 8/4 padding, 20px icon,
//                  S Medium Navy · 100.
//   NumberBadge    Number Badge (7580:1545): white or Blue · 5, 0.5px Light Blue · 40, Link Blue
//                  S Medium, 2/8 padding, at least 29px wide
//   CountTag       the Number Badge next to a tab, filter or section title (blue variant)
//   PriorityBadge  Priority Badge (7520:2266): priority dots and the account's value
// Values from the --pill-*, --number-badge-*, --count-tag-* and --priority-* tokens; the icons
// and dots are the Figma files in @mckesson/design-tokens/icons.

import atRisk from "@mckesson/design-tokens/icons/status-at-risk.svg";
import captured from "@mckesson/design-tokens/icons/status-captured.svg";
import externallySourced from "@mckesson/design-tokens/icons/status-externally-sourced.svg";
import needsReview from "@mckesson/design-tokens/icons/status-needs-review.svg";
import onTrack from "@mckesson/design-tokens/icons/status-on-track.svg";
import overdue from "@mckesson/design-tokens/icons/status-overdue.svg";
import validated from "@mckesson/design-tokens/icons/status-validated.svg";
import priorityHigh from "@mckesson/design-tokens/icons/priority-high.svg";
import priorityMedium from "@mckesson/design-tokens/icons/priority-medium.svg";
import priorityStandard from "@mckesson/design-tokens/icons/priority-standard.svg";
import type { ReactNode } from "react";
import { cx } from "./cx";
import { InfoGlyph } from "./glyphs";
import { PauseFilledIcon } from "./icons";

export type StatusTone =
  | "on_track"
  | "at_risk"
  | "overdue"
  | "info"
  | "paused"
  | "needs_review"
  | "validated"
  | "captured"
  | "externally_sourced";

const STATUS: Record<StatusTone, { box: string; border: string; icon?: string }> = {
  // On Track is teal, with the teal check badge (Figma 2577:43990).
  on_track: { box: "bg-(--pill-teal-bg)", border: "border-(--pill-teal-border)", icon: onTrack },
  at_risk: { box: "bg-(--pill-amber-bg)", border: "border-(--pill-amber-border)", icon: atRisk },
  overdue: { box: "bg-(--pill-red-bg)", border: "border-(--pill-red-border)", icon: overdue },
  // Not a Status Badge in the design system: an information chip with the info glyph.
  info: { box: "bg-(--pill-blue-bg)", border: "border-(--pill-blue-border)" },
  // The SLA clock is stopped: grey, with a pause icon.
  paused: { box: "bg-(--pill-gray-bg)", border: "border-(--pill-gray-border)" },
  needs_review: {
    box: "bg-(--pill-red-bg)",
    border: "border-(--pill-red-border)",
    icon: needsReview,
  },
  validated: {
    box: "bg-(--pill-teal-bg)",
    border: "border-(--pill-teal-border)",
    icon: validated,
  },
  captured: {
    box: "bg-(--pill-captured-bg)",
    border: "border-(--pill-captured-border)",
    icon: captured,
  },
  externally_sourced: {
    box: "bg-(--pill-gray-bg)",
    border: "border-(--pill-sourced-border)",
    icon: externallySourced,
  },
};

export interface StatusBadgeProps {
  tone: StatusTone;
  children: ReactNode;
  /** A count on the right (the hero's Case Breakdown). */
  count?: number;
  /** Stretch, so badges in a column line up (Figma: 131px with a count). */
  wide?: boolean;
  className?: string;
}

export function StatusBadge({ tone, children, count, wide, className }: StatusBadgeProps) {
  const counted = count !== undefined;
  // The Number Badge's outline is a step darker than the teal pill's own (On Track, Validated).
  const t = {
    ...STATUS[tone],
    number:
      tone === "on_track" || tone === "validated"
        ? "border-(--number-badge-on-track-border)"
        : STATUS[tone].border,
  };
  return (
    <span
      data-tone={tone}
      className={cx(
        "rounded-(--pill-radius) text-(--pill-fg) inline-flex items-center gap-1 whitespace-nowrap border-[0.5px] px-2 py-1 text-xs font-medium leading-4",
        counted && "justify-between gap-3",
        wide && "min-w-[8.1875rem]",
        t.box,
        className,
      )}
    >
      <span className="inline-flex items-center gap-1">
        {t.icon ? (
          <img src={t.icon} alt="" width={20} height={20} className="size-5 shrink-0" />
        ) : tone === "paused" ? (
          <span className="text-(--pill-gray-icon) inline-flex size-5 items-center justify-center">
            <PauseFilledIcon size={16} />
          </span>
        ) : (
          <span className="text-(--pill-blue-icon) inline-flex size-5 items-center justify-center">
            <InfoGlyph size={14} />
          </span>
        )}
        {children}
      </span>
      {counted && <NumberBadge className={t.number}>{count}</NumberBadge>}
    </span>
  );
}

export function NumberBadge({
  children,
  variant = "white",
  className,
}: {
  children: ReactNode;
  /** "white" (inside a Status Badge) or "blue" (Blue · 5, beside a title). */
  variant?: "white" | "blue";
  className?: string;
}) {
  return (
    <span
      className={cx(
        "text-(--number-badge-fg) border-(--number-badge-border) inline-flex min-w-[1.8125rem] items-center justify-center rounded-full border-[0.5px] px-2 py-0.5 text-xs font-medium leading-4",
        variant === "blue" ? "bg-(--number-badge-blue-bg)" : "bg-(--number-badge-bg)",
        className,
      )}
    >
      {children}
    </span>
  );
}

/** The count beside a tab, filter or section title: the blue Number Badge; red when urgent. */
export function CountTag({
  children,
  active = false,
  urgent = false,
  className,
}: {
  children: ReactNode;
  /** 20px tall: a 16px line plus 2px above and below (the border sits inside). Link Blue text (a filter section with choices made); Navy · 80 otherwise. */
  active?: boolean;
  /** Red, for a count of things that are failing or overdue. */
  urgent?: boolean;
  className?: string;
}) {
  return (
    <span
      data-urgent={urgent || undefined}
      className={cx(
        "inline-flex h-5 items-center justify-center rounded-full border-[0.5px] px-2 text-xs font-medium leading-4",
        urgent
          ? "bg-(--count-tag-urgent-bg) border-(--count-tag-urgent-border) text-(--count-tag-urgent-fg)"
          : cx(
              "bg-(--count-tag-bg) border-(--count-tag-border)",
              active ? "text-(--count-tag-active-fg)" : "text-(--count-tag-fg)",
            ),
        className,
      )}
    >
      {children}
    </span>
  );
}

export type PriorityLevel = "high" | "medium" | "standard";

const DOTS: Record<PriorityLevel, string> = {
  high: priorityHigh,
  medium: priorityMedium,
  standard: priorityStandard,
};

export interface PriorityBadgeProps {
  level: PriorityLevel;
  /** The amount next to the dots, e.g. "$12M". */
  children: ReactNode;
  /** What the dots mean, for screen readers, e.g. "High priority". */
  label: string;
}

export function PriorityBadge({ level, children, label }: PriorityBadgeProps) {
  return (
    <span className="bg-(--priority-bg) border-(--priority-border) text-(--pill-fg) inline-flex items-center gap-2 whitespace-nowrap rounded-full border-[0.5px] px-2 py-1.5 text-xs font-medium leading-4">
      <img src={DOTS[level]} alt="" width={28} height={8} className="h-2 w-7 shrink-0" />
      <span className="sr-only">{label}, </span>
      {children}
    </span>
  );
}
