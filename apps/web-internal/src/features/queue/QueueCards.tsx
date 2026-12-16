import type { IncomingPractice, QueueCase } from "@mckesson/api-types";
import {
  ArrowForwardGlyph,
  IconButtonLink,
  ProgressBar,
  RecordCard,
  RecordCardGrid,
  type DataTableColumn,
  type RecordCardField,
} from "@mckesson/ui";
import type { ReactNode } from "react";
import { QUEUE } from "../../content/queueCopy";
import { progressTone } from "./columns";
import { rowCallToAction, type CaseActionHandlers } from "./CaseActions";

// The Cards view of the queue (Figma "UI – Dashboard" cards, 2253:8869): one design-system
// RecordCard per case. The heading is the practice and its specialty with the arrow to the
// case; the fields are the role's own table columns, two to a row. A case with an action of
// its own ("Start Onboarding", "Pick up") has it under the fields.

/** A card shows six fields on three rows, in this order (Figma "Card View", 2577:45198). Tenure
 * ("age") is the one left out when a role's table has more.
 *
 * Note for a new role: a card never shows more than six fields. Tenure goes first; if the table
 * still has more than six after that, the ones not named in CARD_ORDER come last and are the
 * ones dropped. Add a new column's key to CARD_ORDER to keep it on the card. */
const CARD_ORDER = ["priority", "goLive", "sla", "progress", "blocker", "next"];
const CARD_FIELD_LIMIT = 6;
const FIRST_TO_DROP = "age";

/** Fields whose value is a pill, a badge or a bar: 8px under the label. */
const ROOMY = new Set(["priority", "sla", "progress"]);

function caseValue(col: DataTableColumn<QueueCase>, c: QueueCase): ReactNode {
  if (col.key === "next") return c.nextAction.label;
  if (col.key === "progress")
    return (
      <span className="flex flex-col gap-0.5 pr-6">
        <ProgressBar value={c.progress} label={`${c.practice} progress`} tone={progressTone(c)} />
        <span className="leading-5">{c.progress}%</span>
      </span>
    );
  return col.cell(c);
}

/** The columns a card shows: the table's, less the practice (the heading) and, past six, tenure;
 * the known ones in card order, any other after them as the table has them. */
function cardColumns<T>(columns: DataTableColumn<T>[]): DataTableColumn<T>[] {
  let shown = columns.filter((col) => col.key !== "practice");
  if (shown.length > CARD_FIELD_LIMIT) shown = shown.filter((col) => col.key !== FIRST_TO_DROP);
  const rank = (col: DataTableColumn<T>) => {
    const at = CARD_ORDER.indexOf(col.key);
    return at < 0 ? CARD_ORDER.length + shown.indexOf(col) : at;
  };
  return [...shown].sort((a, b) => rank(a) - rank(b)).slice(0, CARD_FIELD_LIMIT);
}

function fieldsOf<T>(
  columns: DataTableColumn<T>[],
  value: (col: DataTableColumn<T>) => ReactNode,
): RecordCardField[] {
  return cardColumns(columns).map((col) => ({
    key: col.key,
    label: col.header,
    value: value(col),
    roomy: ROOMY.has(col.key),
  }));
}

export function QueueCards({
  cases,
  columns,
  handlers,
  label,
}: {
  cases: QueueCase[];
  columns: DataTableColumn<QueueCase>[];
  handlers: CaseActionHandlers;
  label: string;
}) {
  return (
    <RecordCardGrid label={label}>
      {cases.map((c) => (
        <RecordCard
          key={c.id}
          title={c.practice}
          subtitle={c.specialty}
          action={
            <IconButtonLink
              to="/internal/cases/$caseId"
              params={{ caseId: c.id }}
              icon={ArrowForwardGlyph}
              label={QUEUE.open(c.practice, c.nextAction.label)}
            />
          }
          fields={fieldsOf(columns, (col) => caseValue(col, c))}
          footer={rowCallToAction(c, handlers)}
        />
      ))}
    </RecordCardGrid>
  );
}

export function IncomingCards({
  items,
  columns,
  label,
}: {
  items: IncomingPractice[];
  columns: DataTableColumn<IncomingPractice>[];
  label: string;
}) {
  return (
    <RecordCardGrid label={label}>
      {items.map((p) => (
        <RecordCard
          key={p.id}
          title={p.practice}
          fields={fieldsOf(columns, (col) => col.cell(p))}
        />
      ))}
    </RecordCardGrid>
  );
}
