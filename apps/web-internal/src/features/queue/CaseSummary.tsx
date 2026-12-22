import type { QueueCase } from "@mckesson/api-types";
import {
  Alert,
  CountTag,
  ProgressStat,
  RingStat,
  SummaryBand,
  SummaryCard,
  SummaryColumn,
  SummaryColumns,
  SummaryField,
  SummaryPair,
  SummaryPanel,
  SummaryStack,
  SummaryText,
  type DataTableColumn,
  type SummaryTone,
  Toggletip,
} from "@mckesson/ui";
import { COLUMNS, EXPANDED } from "../../content/queueCopy";
import { HealthBadge, PriorityValue } from "./columns";
import { fullMoney, isoDate, plural } from "./format";

// What opens under a row (Figma "UI – Dashboard" expanded row, 2340:19822): the case at a glance
// on the left, queue time, the next action's date, the blocker and the next action on the right,
// and progress by function in the band underneath. The row's heading (the practice and "View
// Full Details") is drawn by the table.

const STATE_TONE: Record<QueueCase["functionProgress"][number]["state"], SummaryTone> = {
  ok: "on_track",
  at_risk: "at_risk",
  blocked: "overdue",
};

const NONE = "–";

// The second field of each column sits at the bottom, and Overall Progress (label, bar and percent,
// 54px) is taller than the others. Giving all three that height puts their labels on one line.
const SECOND_ROW = "min-h-[3.375rem]";

export function CaseSummary({
  c,
  columns = [],
}: {
  c: QueueCase;
  /** The table's columns. An open row shows this panel in place of its cells, so every column
   * the panel does not already cover (`EXPANDED.shown`) gets its own card here. */
  columns?: DataTableColumn<QueueCase>[];
}) {
  const extra = columns.filter((col) => !EXPANDED.shown.includes(col.key));
  return (
    <SummaryPanel
      band={
        <SummaryBand>
          {c.functionProgress.map((f) => (
            <RingStat
              key={f.function}
              label={EXPANDED.functionLabels[f.function]}
              percent={f.percent}
              tone={STATE_TONE[f.state]}
              status={EXPANDED.functionStatus[f.state]}
            />
          ))}
        </SummaryBand>
      }
    >
      <SummaryCard className="@3xl:min-h-51">
        <SummaryColumns>
          <SummaryColumn className="flex-none">
            <SummaryField label={EXPANDED.priority}>
              <PriorityValue c={c} />
            </SummaryField>
            <SummaryField label={EXPANDED.estimatedValue} className={SECOND_ROW}>
              {fullMoney(c.estimatedValue)}
            </SummaryField>
          </SummaryColumn>
          <SummaryColumn>
            <SummaryField label={EXPANDED.status}>
              <HealthBadge c={c} />
            </SummaryField>
            <SummaryField label={EXPANDED.overallProgress} className={SECOND_ROW}>
              <ProgressStat
                value={c.progress}
                label={EXPANDED.progressOf(c.practice)}
                tone={c.health}
              />
            </SummaryField>
          </SummaryColumn>
          <SummaryColumn>
            <SummaryField label={EXPANDED.specialty}>{c.specialty}</SummaryField>
            <SummaryField label={EXPANDED.goLive} className={SECOND_ROW}>
              {c.goLiveDate ? isoDate(c.goLiveDate) : NONE}
            </SummaryField>
          </SummaryColumn>
        </SummaryColumns>
      </SummaryCard>

      <SummaryStack>
        {c.status === "declined" && <Alert type="error">{EXPANDED.declineTitle}</Alert>}
        {/* The top pair takes whatever height the main card adds, and the Blocker card keeps its
            own height, so Tenure and Next Action Date line up with the main card's top labels and
            Blocker and Next Action with its bottom ones (20px padding + a 54px field = 94px). */}
        <SummaryPair className="flex-1">
          <SummaryCard size="sm">
            <SummaryField label={EXPANDED.queueTime}>
              {c.daysInQueue <= 0 ? EXPANDED.underADay : plural(c.daysInQueue, "day", "days")}
            </SummaryField>
          </SummaryCard>
          <SummaryCard size="sm">
            <SummaryField label={EXPANDED.nextActionDate}>
              {c.nextActionDate ? isoDate(c.nextActionDate) : NONE}
            </SummaryField>
          </SummaryCard>
        </SummaryPair>
        <SummaryCard size="sm" className="min-h-[5.875rem]">
          <SummaryColumns>
            <SummaryColumn>
              <SummaryField label={EXPANDED.blocker}>
                <SummaryText>
                  {c.blocker?.text ?? EXPANDED.noBlocker}
                  {c.otherIssues.length > 0 && (
                    <span className="ml-2 inline-flex align-middle">
                      <Toggletip
                        text={c.otherIssues.join("\n")}
                        label={COLUMNS.moreIssues(c.otherIssues.length)}
                      >
                        <CountTag>+{c.otherIssues.length}</CountTag>
                      </Toggletip>
                    </span>
                  )}
                </SummaryText>
              </SummaryField>
            </SummaryColumn>
            <SummaryColumn>
              <SummaryField label={EXPANDED.nextAction}>
                <SummaryText>
                  {c.nextAction.label}
                  {c.reassigned && <span className="block">{EXPANDED.reassignedBody}</span>}
                </SummaryText>
              </SummaryField>
            </SummaryColumn>
          </SummaryColumns>
        </SummaryCard>
        {extra.length > 0 && (
          <SummaryPair>
            {extra.map((col) => (
              <SummaryCard key={col.key} size="sm">
                <SummaryField label={col.header}>
                  <SummaryText>{col.cell(c)}</SummaryText>
                </SummaryField>
              </SummaryCard>
            ))}
          </SummaryPair>
        )}
      </SummaryStack>
    </SummaryPanel>
  );
}
