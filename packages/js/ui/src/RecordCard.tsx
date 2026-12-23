// Author: Mehzabeen Malik
//
// Record cards: the cards view of a work queue (Figma "UI – Dashboard" cards, 2253:8869). One
// card per record, in a grid:
//
//   <RecordCardGrid>               three across, 24px apart; two, then one, as the space narrows
//     <RecordCard title subtitle action fields footer />
//
// A card has a Blue · 10 heading (the record's name, L Semibold Navy, over a detail line,
// S Regular Gray · 80, with the card's action at the end) and, under it, its fields two to a
// row with a hairline between rows; the cards in a row of the grid share their row heights, so the
// hairlines line up from card to card. A field is a label (S Regular, Gray · 60) over its value
// (S Medium, Navy · 80). Values from the --record-card-* tokens.

import type { ReactNode } from "react";
import { cx } from "./cx";

export interface RecordCardField {
  key: string;
  label: ReactNode;
  value: ReactNode;
  /** 8px between the label and the value (a pill, a badge, a bar) in place of 4px. */
  roomy?: boolean;
}

export interface RecordCardProps {
  /** The record's name. */
  title: ReactNode;
  /** The line under the name. */
  subtitle?: ReactNode;
  /** At the end of the heading: the way into the record (an icon link). */
  action?: ReactNode;
  /** Shown two to a row, in order. */
  fields: RecordCardField[];
  /** Under the fields, after a hairline: what can be done with the record from here. */
  footer?: ReactNode;
  /** The card's element: "li" inside a <RecordCardGrid>. */
  as?: "li" | "div";
  className?: string;
}

const HAIRLINE = "border-(--record-card-divider) border-t-[0.5px]";

export function RecordCardGrid({
  children,
  label,
  className,
}: {
  /** <RecordCard>s. */
  children: ReactNode;
  /** Names the list for assistive technology. */
  label?: string;
  className?: string;
}) {
  return (
    <div className={cx("@container", className)}>
      <ul
        aria-label={label}
        className="@2xl:grid-cols-2 @5xl:grid-cols-3 m-0 -mb-6 grid list-none grid-cols-1 gap-x-6 gap-y-0 p-0"
      >
        {children}
      </ul>
    </div>
  );
}

export function RecordCard({
  title,
  subtitle,
  action,
  fields,
  footer,
  as: Element = "li",
  className,
}: RecordCardProps) {
  const rows: RecordCardField[][] = [];
  for (let i = 0; i < fields.length; i += 2) rows.push(fields.slice(i, i + 2));
  // The card takes one track of the grid for its heading, one for each row of fields and one for
  // the footer, and lends them to its children (a subgrid), so the cards side by side in the grid
  // share their row heights and the hairlines run straight across. A subgrid inherits the grid's
  // 24px row gap, so the card sets its own to none.
  return (
    <Element
      style={{ gridRow: `span ${rows.length + 2}` }}
      className={cx(
        "bg-(--record-card-bg) border-(--record-card-border) rounded-(--record-card-radius) mb-6 grid grid-rows-subgrid overflow-clip border-[0.5px]",
        className,
      )}
    >
      <div className="bg-(--record-card-header-bg) flex items-center justify-between gap-4 p-4">
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-(--record-card-title-fg) m-0 break-words text-base font-semibold leading-6">
            {title}
          </p>
          {subtitle != null && (
            <p className="text-(--record-card-subtitle-fg) m-0 break-words text-xs leading-4">
              {subtitle}
            </p>
          )}
        </div>
        {action != null && <span className="shrink-0">{action}</span>}
      </div>
      {/* A table cell shown here as a value reads as a value: its muted text is Navy · 80. */}
      <dl className="contents [--table-sub-fg:var(--record-card-value-fg)]">
        {rows.map((row, i) => (
          <div
            key={row[0]!.key}
            className={cx(
              "min-h-(--record-card-row-min-height) mx-5 grid grid-cols-2 gap-4 py-5",
              i > 0 && HAIRLINE,
            )}
          >
            {row.map((field) => (
              <div
                key={field.key}
                className={cx("flex min-w-0 flex-col items-start", field.roomy ? "gap-2" : "gap-1")}
              >
                <dt className="text-(--record-card-label-fg) text-xs leading-4">{field.label}</dt>
                <dd className="text-(--record-card-value-fg) m-0 w-full break-words text-xs font-medium leading-4">
                  {field.value}
                </dd>
              </div>
            ))}
          </div>
        ))}
      </dl>
      {footer != null && (
        <div className={cx(HAIRLINE, "mx-5 flex flex-wrap items-center justify-end gap-3 py-5")}>
          {footer}
        </div>
      )}
    </Element>
  );
}
