import { createRoute, useNavigate } from "@tanstack/react-router";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import {
  OnboardingProgressCard,
  PendingActionsPanel,
  McKessonContactCard,
  CompletionSummary,
} from "../../components/onboarding/execution-hub";
import { Banner, PrimaryButton, Skeleton } from "../../components/common";
import { ErrorFallback } from "../../components/common/ErrorFallback";
import { useOnboardingStatus } from "../../hooks/onboarding/useOnboardingStatus";
import {
  derivePageStage,
  mapStagesToMilestones,
  mapStagesToActionItems,
  isTerminalStage,
  buildCompletionSummary,
} from "../../utils/executionHubMappers";
import { formatDate } from "../../utils/formatters";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/execution-hub",
  validateSearch: (search: Record<string, unknown>) => ({
    submissionId:
      typeof search.submissionId === "string" && /^[a-zA-Z0-9\-_]{1,64}$/.test(search.submissionId)
        ? search.submissionId
        : undefined,
  }),
  component: ExecutionHubPage,
});

function ExecutionHubPage() {
  const { submissionId } = Route.useSearch();
  const { customer, customerId } = useOnboardingNav();
  const navigate = useNavigate();

  const { data, isPending, error, refetch } = useOnboardingStatus(submissionId ?? "", {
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
          message="Navigate here after completing the onboarding wizard, or use a direct link."
        />
      </div>
    );
  }

  if (isPending) {
    return (
      <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
        <Skeleton className="rounded-card h-32" />
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <Skeleton className="rounded-card h-48" />
          <Skeleton className="rounded-card h-48" />
        </div>
        <Skeleton className="rounded-card h-40" />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-4xl py-8">
        <ErrorFallback
          error={error instanceof Error ? error : new Error("Failed to load submission status")}
          onRetry={refetch}
        />
      </div>
    );
  }

  const stage = derivePageStage(data.currentStage);
  const milestones = mapStagesToMilestones(data.stages);
  const actionItems = mapStagesToActionItems(data.stages);
  const completedCount = milestones.filter((m) => m.status === "complete").length;
  const summary = customer ? buildCompletionSummary(customer) : [];

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
      <div className="bg-sidebar-gradient rounded-card px-8 py-10">
        <h1 className="text-surface text-2xl font-semibold">Execution Hub</h1>
        <p className="text-sidebar-muted mt-2 text-sm">
          Submitted {formatDate(data.submittedAt)} · Account {customerId}
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <OnboardingProgressCard
          stage={stage}
          completedCount={completedCount}
          totalCount={milestones.length}
          milestones={milestones}
        />
        <McKessonContactCard />
      </div>

      {actionItems.length > 0 && <PendingActionsPanel items={actionItems} />}

      {summary.length > 0 && <CompletionSummary sections={summary} />}

      <div className="flex justify-end">
        <PrimaryButton
          onClick={() =>
            navigate({
              to: "/onboarding/status-updates",
              search: { customerId, submissionId },
            })
          }
        >
          View Status Updates
        </PrimaryButton>
      </div>
    </div>
  );
}
