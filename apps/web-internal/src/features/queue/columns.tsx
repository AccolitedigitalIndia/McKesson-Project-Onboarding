import {
  CASE_HEALTH_LABELS,
  CASE_OUTCOME_LABELS,
  CASE_PRIORITY_LABELS,
  PACKET_STATUS_LABELS,
  type IncomingPractice,
  type PacketStatus,
  type QueueCase,
} from "@mckesson/api-types";
import {
  CellText,
  CheckIcon,
  CountTag,
  EditGlyph,
  PriorityBadge,
  ProgressBar,
  type ProgressTone,
  RowLink,
  StatusBadge,
  Toggletip,
  WarningIcon,
  type DataTableColumn,
} from "@mckesson/ui";
import { COLUMNS } from "../../content/queueCopy";
import { blockerText, ownerName } from "./filters";
import { days, daysFromToday, fullMoney, isoDate, money } from "./format";
import type { ColumnKey } from "./roles";
import { TextWithTag } from "./TextWithTag";

// Cells of the queue table (Figma "UI – Dashboard" List, 2305:53729) and the cards view. Built
// only from design-system components and tokens.

type Col = DataTableColumn<QueueCase>;

export interface ColumnContext {
  role: string;
  /** Team Lead: open the assign-owner dialog. */
  onAssign: (c: QueueCase) => void;
}

/** Status (On Track / At Risk / Overdue), the outcome of an archived case, or "On Hold" when the
 * clock is stopped for the viewer's role (for example Credit waiting on Onboarding). */
export function HealthBadge({ c }: { c: QueueCase }) {
  // One width for every status, so the badges line up down the column: the width of the widest
  // label ("On Track", about 91px), so the rest are padded out to match it.
  const width = "min-w-[5.75rem]";
  if (c.outcome && c.status !== "declined")
    return (
      <StatusBadge tone="on_track" className={width}>
        {CASE_OUTCOME_LABELS[c.outcome]}
      </StatusBadge>
    );
  if (c.slaPaused)
    return (
      <StatusBadge tone="paused" className={width}>
        {COLUMNS.slaPaused}
      </StatusBadge>
    );
  return (
    <StatusBadge tone={c.health} className={width}>
      {CASE_HEALTH_LABELS[c.health]}
    </StatusBadge>
  );
}

/** Priority dots and the estimated annual spend. */
export function PriorityValue({
  c,
}: {
  c: { priority: QueueCase["priority"]; estimatedValue: number };
}) {
  return (
    <PriorityBadge level={c.priority} label={`${CASE_PRIORITY_LABELS[c.priority]} priority`}>
      {money(c.estimatedValue)}
    </PriorityBadge>
  );
}

function PracticeCell({ c, declined }: { c: QueueCase; declined?: boolean }) {
  return (
    <span className="flex flex-col items-start gap-1">
      <RowLink
        to="/internal/cases/$caseId"
        params={{ caseId: c.id }}
        title={c.practice}
        className="line-clamp-2 max-w-full"
      >
        {c.practice}
      </RowLink>
      {declined && c.status === "declined" && (
        <StatusBadge tone="overdue">{COLUMNS.creditDeclined}</StatusBadge>
      )}
    </span>
  );
}

function BlockerCell({ c }: { c: QueueCase }) {
  const text = blockerText(c);
  if (!text) return <CellText tone="muted">{COLUMNS.notBlocked}</CellText>;
  const more = c.otherIssues;
  return (
    <CellText tone="muted" className="block pr-2">
      <TextWithTag
        text={text}
        tagKey={more.length}
        tag={
          more.length > 0 && (
            <Toggletip text={more.join("\n")} label={COLUMNS.moreIssues(more.length)}>
              <CountTag active>+{more.length}</CountTag>
            </Toggletip>
          )
        }
      />
    </CellText>
  );
}

/** What happens next, then who owns it and whether the case waits on the customer or McKesson. */
export function NextActionCell({ c }: { c: QueueCase }) {
  const owner = c.nextAction.mine ? "You" : c.nextAction.ownerLabel;
  const waiting = COLUMNS.waitingSub(owner, c.waitingOn.label);
  return (
    <CellText tone="muted" className="flex flex-col">
      <span className="truncate" title={c.nextAction.label}>
        {c.nextAction.label}
      </span>
      <span className="truncate" title={waiting}>
        {waiting}
      </span>
    </CellText>
  );
}

function GoLiveCell({ c }: { c: QueueCase }) {
  const late =
    daysFromToday(c.goLiveDate) < 0 && !c.outcome && !["complete", "declined"].includes(c.status);
  return late ? (
    <CellText tone="danger" title={COLUMNS.pastDue}>
      {isoDate(c.goLiveDate)}
      <span className="sr-only"> ({COLUMNS.pastDue})</span>
    </CellText>
  ) : (
    <CellText tone="strong">{isoDate(c.goLiveDate)}</CellText>
  );
}

/** The bar takes the colour of the status beside it: teal On Track, orange At Risk, red Overdue.
 * A closed case's badge is green, so its bar is teal. */
export function progressTone(c: QueueCase): ProgressTone {
  if (c.outcome && c.status !== "declined") return "default";
  return c.health === "overdue" ? "red" : c.health === "at_risk" ? "amber" : "default";
}

function ProgressCell({ c }: { c: QueueCase }) {
  return (
    <span className="flex w-16 flex-col gap-0.5 pt-2.5">
      <ProgressBar value={c.progress} label={`${c.practice} progress`} tone={progressTone(c)} />
      <span className="font-medium leading-5">{c.progress}%</span>
    </span>
  );
}

/** The owner as a link with the edit mark (Figma "UI – Dashboard", 2577:39701): the owner's name,
 * or "Assign" while there is none, in S Medium Link Blue; it opens the assign dialog. Someone who
 * can't assign sees the name as plain text. */
function OwnerActionCell({ c, onAssign }: { c: QueueCase; onAssign: (c: QueueCase) => void }) {
  const can = c.actions.includes("assign_owner");
  if (!can) return <>{c.owner ? c.owner.name : COLUMNS.unassigned}</>;
  return (
    <button
      type="button"
      onClick={() => onAssign(c)}
      aria-label={
        c.owner ? COLUMNS.changeOwner(c.owner.name, c.practice) : COLUMNS.assignOwner(c.practice)
      }
      className="text-(--link-fg) rounded-(--link-focus-radius) focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-(--focus-ring-offset) focus-visible:outline-(--link-focus-ring) inline-flex cursor-pointer items-center gap-1 text-left text-xs font-medium leading-4 hover:underline"
    >
      {c.owner ? c.owner.name : COLUMNS.assign}
      <EditGlyph />
    </button>
  );
}

function StageCell({ c }: { c: QueueCase }) {
  if (!c.stage) return <CellText tone="muted">–</CellText>;
  return (
    <span className="inline-flex items-center gap-1">
      {c.stage.label}
      <Toggletip text={c.stage.description} label={`About ${c.stage.label}`} />
    </span>
  );
}

const PACKET_ORDER: PacketStatus[] = ["not_sent", "sent", "received", "completed"];

/** The packet that needs attention first ("Pfizer: Sent", Figma 2577:45368), then a count tag for
 * the others, whose toggletip lists every packet with its status. */
function PacketsCell({ c }: { c: QueueCase }) {
  if (!c.packets.length) return <CellText tone="muted">–</CellText>;
  const line = (p: QueueCase["packets"][number]) =>
    `${p.manufacturer}: ${PACKET_STATUS_LABELS[p.status]}`;
  const ordered = [...c.packets].sort(
    (a, b) => PACKET_ORDER.indexOf(a.status) - PACKET_ORDER.indexOf(b.status),
  );
  const more = ordered.length - 1;
  return (
    <CellText className="block pr-2">
      <TextWithTag
        text={line(ordered[0]!)}
        tagKey={more}
        tag={
          more > 0 && (
            <Toggletip
              text={ordered.map(line).join("\n")}
              label={`${more} more ${more === 1 ? "packet" : "packets"}`}
            >
              <CountTag active>+{more}</CountTag>
            </Toggletip>
          )
        }
      />
    </CellText>
  );
}

function IssuesCell({ c }: { c: QueueCase }) {
  return c.releaseIssueCount ? (
    <CellText icon={WarningIcon} iconTone="warning">
      {COLUMNS.issuesOpen(c.releaseIssueCount)}
    </CellText>
  ) : (
    <CellText tone="muted" icon={CheckIcon} iconTone="success">
      {COLUMNS.noIssues}
    </CellText>
  );
}

/** Column headers that should read as the role's own stage name. */
export function stageHeader(role: string): string {
  return role === "gpo.specialist"
    ? COLUMNS.enrollment
    : role === "mdm.specialist"
      ? COLUMNS.handoff
      : COLUMNS.stage;
}

export function buildColumn(key: ColumnKey, ctx: ColumnContext): Col {
  switch (key) {
    case "practice":
    case "practiceDeclined":
      return {
        key: "practice",
        header: COLUMNS.practice,
        width: "minmax(171px, 1.6fr)",
        sortable: true,
        cell: (c) => <PracticeCell c={c} declined={key === "practiceDeclined"} />,
      };
    case "priority":
      return {
        key: "priority",
        header: COLUMNS.priority,
        info: COLUMNS.priorityInfo,
        width: "104px",
        sortable: true,
        cell: (c) => <PriorityValue c={c} />,
      };
    case "progress":
      return {
        key: "progress",
        header: COLUMNS.progress,
        collapse: 3,
        width: "90px",
        sortable: true,
        cell: (c) => <ProgressCell c={c} />,
      };
    case "sla":
      return {
        key: "sla",
        header: COLUMNS.status,
        info: COLUMNS.statusInfo,
        width: "104px",
        sortable: true,
        cell: (c) => <HealthBadge c={c} />,
      };
    case "age":
      return {
        key: "age",
        header: COLUMNS.age,
        info: COLUMNS.ageInfo,
        collapse: 2.5,
        // Hugs the heading: "Tenure", its info icon and its sort arrow (about 73px).
        width: "74px",
        sortable: true,
        cell: (c) => <CellText tone="muted">{days(c.daysInQueue)}</CellText>,
      };
    case "blocker":
      return {
        key: "blocker",
        header: COLUMNS.blocker,
        collapse: 1,
        width: "minmax(140px, 1fr)",
        sortable: true,
        cell: (c) => <BlockerCell c={c} />,
      };
    case "next":
      return {
        key: "next",
        header: COLUMNS.next,
        width: "minmax(132px, 1fr)",
        sortable: true,
        cell: (c) => <NextActionCell c={c} />,
      };
    case "goLive":
      return {
        key: "goLive",
        header: COLUMNS.goLive,
        width: "92px",
        sortable: true,
        cell: (c) => <GoLiveCell c={c} />,
      };
    case "owner":
      return {
        key: "owner",
        header: COLUMNS.owner,
        width: "140px",
        sortable: true,
        cell: ownerName,
      };
    case "onboardingOwner":
      return {
        key: "owner",
        header: COLUMNS.onboardingOwner,
        width: "150px",
        sortable: true,
        cell: ownerName,
      };
    case "ownerAct":
      return {
        key: "owner",
        header: COLUMNS.owner,
        width: "170px",
        sortable: true,
        cell: (c) => <OwnerActionCell c={c} onAssign={ctx.onAssign} />,
      };
    case "outcome":
      return {
        key: "outcome",
        header: COLUMNS.outcome,
        width: "170px",
        sortable: true,
        cell: (c) => (c.outcome ? CASE_OUTCOME_LABELS[c.outcome] : "–"),
      };
    case "closedOn":
      return {
        key: "closedOn",
        header: COLUMNS.closedOn,
        width: "120px",
        sortable: true,
        cell: (c) => (c.closedOn ? isoDate(c.closedOn) : "–"),
      };
    case "value":
      return {
        key: "value",
        header: COLUMNS.value,
        width: "110px",
        sortable: true,
        cell: (c) => fullMoney(c.estimatedValue),
      };
    case "stage":
      return {
        key: "stage",
        header: stageHeader(ctx.role),
        width: "150px",
        sortable: true,
        cell: (c) => <StageCell c={c} />,
      };
    case "packets":
      return {
        key: "packets",
        header: COLUMNS.packets,
        info: COLUMNS.packetsInfo,
        collapse: 0.5,
        width: "minmax(170px, 1.4fr)",
        sortable: true,
        cell: (c) => <PacketsCell c={c} />,
      };
    case "dataPackage":
      return {
        key: "dataPackage",
        header: COLUMNS.dataPackage,
        collapse: 2,
        width: "minmax(150px, 1.2fr)",
        cell: (c) =>
          c.dataPackage ? (
            <CellText tone="muted">
              {COLUMNS.dataPackageValue(
                c.dataPackage.fields,
                c.dataPackage.documentsReceived,
                c.dataPackage.documentsTotal,
              )}
            </CellText>
          ) : (
            "–"
          ),
      };
    case "issues":
      return {
        key: "issues",
        header: COLUMNS.issues,
        info: COLUMNS.issuesInfo,
        width: "140px",
        sortable: true,
        cell: (c) => <IssuesCell c={c} />,
      };
    case "waitingOn":
      return {
        key: "waitingOn",
        header: COLUMNS.waitingOn,
        collapse: 1.2,
        width: "120px",
        sortable: true,
        cell: (c) => c.waitingOn.label,
      };
  }
}

// ── Incoming (Team Lead): practices, not cases ────────────────────────────────────────────────

export const INCOMING_COLUMNS: DataTableColumn<IncomingPractice>[] = [
  {
    key: "practice",
    header: COLUMNS.practice,
    width: "minmax(175px, 1.4fr)",
    sortable: true,
    cell: (p) => <span className="font-semibold">{p.practice}</span>,
  },
  {
    key: "owner",
    header: COLUMNS.owner,
    width: "150px",
    sortable: true,
    cell: (p) => p.ownerName ?? COLUMNS.unassigned,
  },
  { key: "size", header: COLUMNS.size, width: "110px", sortable: true, cell: (p) => p.size },
  {
    key: "arrival",
    header: COLUMNS.expectedArrival,
    width: "150px",
    sortable: true,
    cell: (p) => isoDate(p.expectedArrival),
  },
  { key: "rep", header: COLUMNS.salesRep, width: "150px", sortable: true, cell: (p) => p.salesRep },
  {
    key: "priority",
    header: COLUMNS.priority,
    info: COLUMNS.priorityInfo,
    width: "120px",
    sortable: true,
    cell: (p) => <PriorityValue c={p} />,
  },
];

export const INCOMING_SORT: Record<string, (p: IncomingPractice) => string | number> = {
  practice: (p) => p.practice.toLowerCase(),
  owner: (p) => p.ownerName ?? "",
  size: (p) => ({ Large: 0, Mid: 1, Small: 2 })[p.size] ?? 3,
  arrival: (p) => p.expectedArrival,
  rep: (p) => p.salesRep,
  priority: (p) => -p.estimatedValue,
};

export function sortIncoming(
  list: IncomingPractice[],
  key = "arrival",
  dir: "asc" | "desc" = "asc",
) {
  const value =
    (Object.hasOwn(INCOMING_SORT, key) ? INCOMING_SORT[key] : null) ?? INCOMING_SORT.arrival!;
  const sign = dir === "desc" ? -1 : 1;
  return [...list].sort((a, b) => {
    const x = value(a);
    const y = value(b);
    return (x > y ? 1 : x < y ? -1 : 0) * sign;
  });
}
