import { createRoute, useNavigate } from "@tanstack/react-router";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { Banner, SecondaryButton, Skeleton } from "../../components/common";
import { ErrorFallback } from "../../components/common/ErrorFallback";
import { StatusFeedList } from "../../components/onboarding/status/StatusFeedList";
import { ActionRequiredAlert } from "../../components/onboarding/status/ActionRequiredAlert";
import { MilestoneAchievement } from "../../components/onboarding/status/MilestoneAchievement";
import { useOnboardingStatus } from "../../hooks/onboarding/useOnboardingStatus";
import { isTerminalStage } from "../../utils/executionHubMappers";
import { mapStatusResponseToFeedData } from "../../utils/statusUpdateMappers";
import { formatDate } from "../../utils/formatters";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/status-updates",
  validateSearch: (search: Record<string, unknown>) => ({
    submissionId:
      typeof search.submissionId === "string" && /^[a-zA-Z0-9\-_]{1,64}$/.test(search.submissionId)
        ? search.submissionId
        : undefined,
  }),
  component: StatusUpdatesPage,
});

function StatusUpdatesPage() {
  const { submissionId } = Route.useSearch();
  const { customer, customerId } = useOnboardingNav();
  const navigate = useNavigate();
  const practiceName = customer?.businessInfo.legalName ?? "the customer";

  function goToExecutionHub() {
    navigate({ to: "/onboarding/execution-hub", search: { customerId, submissionId } });
  }

  const { data, isPending, isError, error, refetch } = useOnboardingStatus(submissionId ?? "", {
    enabled: !!submissionId,
    refetchInterval: (query) => {
      const d = query.state.data;
      if (!d || isTerminalStage(d.currentStage, d.stages)) return false;
      return 3_000;
    },
  });

  if (!submissionId) {
    return (
      <div className="mx-auto max-w-4xl py-8">
        <Banner
          variant="warning"
          title="No submission found"
          message="Navigate here from the Execution Hub, or use a direct link with a valid submission ID."
        />
      </div>
    );
  }

  if (isPending) {
    return (
      <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
        <Skeleton className="rounded-card h-32" />
        <Skeleton className="rounded-card h-16" />
        <Skeleton className="rounded-card h-64" />
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="mx-auto max-w-4xl py-8">
        <ErrorFallback
          error={error instanceof Error ? error : new Error("Failed to load submission status")}
          onRetry={refetch}
        />
      </div>
    );
  }

  const { events, hasBlockingItems, latestMilestone } = mapStatusResponseToFeedData(data);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
      <div className="bg-sidebar-gradient rounded-card px-8 py-10">
        <h1 className="text-surface text-2xl font-semibold">Status Updates</h1>
        <p className="text-sidebar-muted mt-2 text-sm">
          Onboarding milestones and required actions for {practiceName}.
        </p>
        <p className="text-sidebar-muted mt-1 text-xs">
          Submitted {formatDate(data.submittedAt)} · Account {customerId}
        </p>
      </div>

      {hasBlockingItems && (
        <ActionRequiredAlert
          title="Action Required"
          message="One or more stages require your attention before onboarding can proceed."
          ctaLabel="Back to Execution Hub"
          onCta={goToExecutionHub}
        />
      )}

      {latestMilestone && (
        <MilestoneAchievement
          title={latestMilestone.title}
          description={latestMilestone.description}
          date={latestMilestone.date}
          announce={true}
        />
      )}

      <div className="bg-surface rounded-card border-border overflow-hidden border">
        <div className="border-border flex items-center justify-between gap-4 border-b px-6 py-4">
          <span className="text-text-primary text-base font-semibold">Activity Feed</span>
          <span className="text-text-secondary text-xs font-medium uppercase tracking-wide">
            {events.length} {events.length === 1 ? "update" : "updates"}
          </span>
        </div>
        <div className="p-6">
          <StatusFeedList
            events={events}
            emptyTitle="No updates yet"
            emptyMessage="Check back soon for onboarding progress."
          />
        </div>
      </div>

      <div className="flex">
        <SecondaryButton onClick={goToExecutionHub}>Back to Execution Hub</SecondaryButton>
      </div>
    </div>
  );
}
