import { CASE_HEALTH_LABELS, type QueueCase } from "@mckesson/api-types";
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
            <SummaryField label={EXPANDED.status}>
              <HealthBadge c={c} />
            </SummaryField>
          </SummaryColumn>
          <SummaryColumn>
            <SummaryField label={EXPANDED.overallProgress}>
              <ProgressStat
                value={c.progress}
                label={EXPANDED.progressOf(c.practice)}
                tone={c.health}
                status={CASE_HEALTH_LABELS[c.health]}
              />
            </SummaryField>
            <SummaryField label={EXPANDED.estimatedValue}>
              {fullMoney(c.estimatedValue)}
            </SummaryField>
          </SummaryColumn>
          <SummaryColumn>
            <SummaryField label={EXPANDED.specialty}>{c.specialty}</SummaryField>
            <SummaryField label={EXPANDED.goLive}>
              {c.goLiveDate ? isoDate(c.goLiveDate) : NONE}
            </SummaryField>
          </SummaryColumn>
        </SummaryColumns>
      </SummaryCard>

      <SummaryStack>
        {c.status === "declined" && <Alert type="error">{EXPANDED.declineTitle}</Alert>}
        <SummaryPair>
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
        <SummaryCard size="sm" fill>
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
                        <CountTag active>+{c.otherIssues.length}</CountTag>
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
