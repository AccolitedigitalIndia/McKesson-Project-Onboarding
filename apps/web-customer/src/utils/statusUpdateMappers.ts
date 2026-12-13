import type {
  ActivationStage,
  ActivationStageItem,
  ActivationStageStatus,
  OnboardingStatusResponse,
  StatusEvent,
  StatusVariant,
} from "@mckesson/api-types";

export type MilestoneSummary = { title: string; description: string; date: string };

export type StatusEventsResult = {
  events: StatusEvent[];
  hasBlockingItems: boolean;
  latestMilestone: MilestoneSummary | null;
};

const STAGE_MESSAGES: Record<
  ActivationStage,
  { in_progress: string; complete: string; failed: string; blocked: string }
> = {
  queued: {
    in_progress: "Submission received — queued for processing.",
    complete: "Submission queued and ready for review.",
    failed: "Submission could not be queued. Contact support.",
    blocked: "Submission is on hold. Contact support.",
  },
  broker_checks: {
    in_progress: "Broker verification in progress.",
    complete: "Broker checks passed.",
    failed: "Broker verification failed. Action required.",
    blocked: "Broker verification on hold — awaiting additional review.",
  },
  compliance_review: {
    in_progress: "Compliance review underway.",
    complete: "Compliance review approved.",
    failed: "Compliance review flagged an issue. Review required.",
    blocked: "Compliance review on hold — awaiting manual review.",
  },
  account_provisioning: {
    in_progress: "Account provisioning in progress.",
    complete: "Account provisioned successfully.",
    failed: "Account provisioning encountered an error.",
    blocked: "Account provisioning on hold. Contact support.",
  },
  activated: {
    in_progress: "Activation finalizing.",
    complete: "Account activated — onboarding complete.",
    failed: "Activation could not be completed. Contact support.",
    blocked: "Activation on hold — contact support to resolve.",
  },
};

const STAGE_STATUS_VARIANT: Record<Exclude<ActivationStageStatus, "pending">, StatusVariant> = {
  complete: "success",
  in_progress: "pending",
  failed: "error",
  blocked: "warning",
};

const dateFormatter = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
});

const timeFormatter = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
});

type ActiveStageItem = ActivationStageItem & {
  status: Exclude<ActivationStageStatus, "pending">;
};

function buildMessage(stage: ActiveStageItem): string {
  const copy = STAGE_MESSAGES[stage.id];
  const base =
    stage.status === "complete"
      ? copy.complete
      : stage.status === "in_progress"
        ? copy.in_progress
        : stage.status === "blocked"
          ? copy.blocked
          : copy.failed;

  if ((stage.status === "failed" || stage.status === "blocked") && stage.failureReason) {
    // Compute exact budget so combined message stays within safeString(500) contract.
    // Guard: if base alone is near the limit, skip the separator to avoid overflow.
    const SEPARATOR = " — "; // 3 UTF-16 code units
    const maxReasonLength = 500 - base.length - SEPARATOR.length;
    if (maxReasonLength <= 0) return base;
    const reason = stage.failureReason.slice(0, maxReasonLength);
    return `${base}${SEPARATOR}${reason}`;
  }
  return base;
}

export function mapStatusResponseToFeedData(data: OnboardingStatusResponse): StatusEventsResult {
  const baseDate = new Date(data.submittedAt);
  const validBase = !isNaN(baseDate.getTime());

  // Only stages that have progressed past pending appear in the feed
  const activeStages = data.stages.filter((s): s is ActiveStageItem => s.status !== "pending");

  const events: StatusEvent[] = activeStages.map((stage, index) => {
    const eventDate = validBase ? new Date(baseDate.getTime() + index * 5 * 60 * 1000) : null;

    return {
      id: stage.id,
      date: eventDate ? dateFormatter.format(eventDate) : data.submittedAt,
      time: eventDate ? timeFormatter.format(eventDate) : "",
      message: buildMessage(stage),
      status: STAGE_STATUS_VARIANT[stage.status],
    };
  });

  const hasBlockingItems = data.stages.some((s) => s.status === "failed" || s.status === "blocked");

  // Last completed stage (highest index) drives the milestone card
  const lastCompleteIdx = activeStages.reduceRight(
    (found, s, i) => (found === -1 && s.status === "complete" ? i : found),
    -1,
  );

  let latestMilestone: MilestoneSummary | null = null;
  if (lastCompleteIdx !== -1) {
    const stage = activeStages[lastCompleteIdx];
    const milestoneDate = validBase
      ? new Date(baseDate.getTime() + lastCompleteIdx * 5 * 60 * 1000)
      : null;

    const isActivated = stage.id === "activated";
    const title = isActivated
      ? "Onboarding Complete — Account Activated"
      : STAGE_MESSAGES[stage.id].complete;

    let description = stage.label;
    if (isActivated) {
      const completedIso = data.completedAt ?? data.submittedAt;
      const d = new Date(completedIso);
      description = !isNaN(d.getTime()) ? `Completed ${dateFormatter.format(d)}` : stage.label;
    }

    latestMilestone = {
      title,
      description,
      date: milestoneDate ? dateFormatter.format(milestoneDate) : data.submittedAt,
    };
  }

  return { events, hasBlockingItems, latestMilestone };
}
