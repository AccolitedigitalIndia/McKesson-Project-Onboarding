import { SectionCard, SectionCardHeader, StatusIndicator } from "../../common";

type MilestoneStatus = "complete" | "in-progress" | "pending";

interface Milestone {
  id: string;
  label: string;
  status: MilestoneStatus;
}

interface OnboardingProgressCardProps {
  stage: "in-review" | "activating";
  completedCount: number;
  totalCount: number;
  milestones: Milestone[];
}

const STAGE_CONFIG = {
  "in-review": {
    label: "In Review",
    badgeClass: "bg-warning-bg text-warning-text",
    barClass: "bg-cta",
  },
  activating: {
    label: "Activating",
    badgeClass: "bg-success-bg text-success-text",
    barClass: "bg-success",
  },
};

const MILESTONE_STATUS_MAP: Record<MilestoneStatus, "success" | "warning" | "pending"> = {
  complete: "success",
  "in-progress": "warning",
  pending: "pending",
};

export function OnboardingProgressCard({
  stage,
  completedCount,
  totalCount,
  milestones,
}: OnboardingProgressCardProps) {
  const { label, badgeClass, barClass } = STAGE_CONFIG[stage];
  const progressPct =
    totalCount > 0 ? Math.min(100, Math.round((completedCount / totalCount) * 100)) : 0;

  return (
    <SectionCard>
      <SectionCardHeader
        title="Onboarding Progress"
        helperLabel={`${completedCount} of ${totalCount} milestones complete`}
      />
      <div className="flex flex-col gap-5 p-6">
        {/* Stage badge + progress bar */}
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span
              className={`${badgeClass} rounded-badge px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.14em]`}
            >
              {label}
            </span>
            <span className="text-text-secondary text-xs font-medium">{progressPct}%</span>
          </div>
          <div className="bg-surface-accent rounded-badge h-2 w-full overflow-hidden">
            <div
              className={`${barClass} rounded-badge h-2 transition-all duration-500`}
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>

        {/* Milestone list */}
        <div className="flex flex-col gap-2">
          {milestones.map((milestone) => (
            <div key={milestone.id} className="flex items-center gap-3">
              <StatusIndicator
                status={MILESTONE_STATUS_MAP[milestone.status]}
                label={milestone.label}
              />
              <span
                className={`text-sm ${
                  milestone.status === "complete"
                    ? "text-text-secondary line-through"
                    : "text-text-primary"
                }`}
              >
                {milestone.label}
              </span>
            </div>
          ))}
        </div>
      </div>
    </SectionCard>
  );
}
