import { createRoute, Link } from "@tanstack/react-router";
import type { RegulatoryVerificationRecord } from "@mckesson/api-types";
import { Route as internalLayoutRoute } from "../__layout";
import { CustomerReview } from "../../../components/internal/CustomerReview";
import { Banner, SecondaryButton } from "../../../components/common";
import { SkeletonCard } from "../../../components/common/Skeleton";
import { useInsights, useValidation } from "../../../hooks/onboarding";
import { useCustomerQuery } from "../../../hooks/useOnboardingQueries";
import { ApiError } from "../../../services/onboardingApi";
import { ARCHETYPE_LABELS } from "../../../lib/internal/mockPipelineData";
import { getMockCustomerExtras } from "../../../lib/internal/mockCustomerReview";
import { toCustomerReviewData } from "../../../lib/internal/toCustomerReviewData";

// M1.4 — customer detail / review route.
//
// Wired to the I1.2 query hooks for the fields with real API support
// (customer profile, regulatory validations, AI insights). Documents,
// internal review notes, and the onboarding-progress overlay still come
// from local mocks via getMockCustomerExtras until the corresponding
// backend endpoints land:
//   - TODO(B1.3): swap extras.documents for a real documents-list endpoint.
//   - TODO(B1):   swap extras.internal for a real risk-scoring service.
//   - TODO(B1):   swap extras.onboarding for a "GET onboarding state by
//                 customer id" endpoint. Today /onboarding/{id}/status is
//                 keyed by submission_id (post-submit) and doesn't cover
//                 the pre-submit wizard view this page needs.

export const Route = createRoute({
  getParentRoute: () => internalLayoutRoute,
  path: "/customer/$customerId",
  component: CustomerDetailPage,
});

function CustomerDetailPage() {
  const { customerId } = Route.useParams();

  const customerQuery = useCustomerQuery(customerId);
  const validationQuery = useValidation(customerId);
  const insightsQuery = useInsights(customerId);

  const isLoading = customerQuery.isLoading || validationQuery.isLoading || insightsQuery.isLoading;
  const isError = customerQuery.isError || validationQuery.isError || insightsQuery.isError;

  if (customerQuery.error instanceof ApiError && customerQuery.error.status === 404) {
    // 404 on the customer endpoint = no such customer; render the
    // dedicated empty state instead of a generic retry banner.
    return <CustomerNotFound customerId={customerId} />;
  }

  return (
    <div className="px-6 py-8 md:px-12 xl:px-[135px]">
      {isLoading ? (
        <DetailSkeleton />
      ) : isError ? (
        <DetailError
          message={firstErrorMessage(customerQuery, validationQuery, insightsQuery)}
          onRetry={() => {
            customerQuery.refetch();
            validationQuery.refetch();
            insightsQuery.refetch();
          }}
          isRetrying={
            customerQuery.isRefetching || validationQuery.isRefetching || insightsQuery.isRefetching
          }
        />
      ) : customerQuery.data ? (
        <DetailLoaded
          customerId={customerId}
          profile={customerQuery.data}
          validations={validationQuery.data?.records ?? []}
          insights={insightsQuery.data ?? []}
        />
      ) : null}
    </div>
  );
}

interface DetailLoadedProps {
  customerId: string;
  profile: NonNullable<ReturnType<typeof useCustomerQuery>["data"]>;
  validations: RegulatoryVerificationRecord[];
  insights: NonNullable<ReturnType<typeof useInsights>["data"]>;
}

function DetailLoaded({ customerId, profile, validations, insights }: DetailLoadedProps) {
  const extras = getMockCustomerExtras(customerId, profile.updatedAt);
  const data = toCustomerReviewData(profile, validations, insights, extras);
  const displayName = data.customer.dba ?? data.customer.legalName;
  // Resolved server-side via B1.9: GET /customer/{id} now returns
  // currentSubmission for any customer whose onboarding has been submitted.
  // Null means the customer is still in draft — ActionsPanel renders a
  // disabled state in that case.
  const submissionId = profile.currentSubmission?.submissionId ?? null;

  return (
    <>
      <header className="mb-6 flex flex-col gap-1">
        <p className="text-text-secondary text-[10px] font-normal uppercase tracking-[1.4px]">
          <Link to="/internal/pipeline" className="hover:text-primary">
            Command Center · Pipeline
          </Link>{" "}
          / Customer Review
        </p>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h1 className="text-text-primary text-2xl font-semibold leading-tight">{displayName}</h1>
          <Link
            to="/internal/customer/$customerId/comms"
            params={{ customerId }}
            className="text-primary hover:text-primary-hover text-sm font-medium"
          >
            Communications →
          </Link>
        </div>
        <p className="text-text-secondary text-sm">
          {ARCHETYPE_LABELS[data.customer.archetype]} · Read-only mirror of the customer's submitted
          data, plus internal-only review fields.
        </p>
      </header>
      <CustomerReview data={data} submissionId={submissionId} />
    </>
  );
}

function DetailSkeleton() {
  return (
    <div role="status" aria-label="Loading customer review" className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <div className="bg-surface-muted h-3 w-48 animate-pulse rounded" />
        <div className="bg-surface-muted h-7 w-72 animate-pulse rounded" />
        <div className="bg-surface-muted h-3 w-96 animate-pulse rounded" />
      </div>
      <SkeletonCard rows={6} />
      <SkeletonCard rows={4} />
      <SkeletonCard rows={4} />
      <SkeletonCard rows={3} />
      <SkeletonCard rows={3} />
    </div>
  );
}

interface DetailErrorProps {
  message: string;
  onRetry: () => void;
  isRetrying: boolean;
}

function DetailError({ message, onRetry, isRetrying }: DetailErrorProps) {
  return (
    <div className="flex flex-col gap-3">
      <Banner variant="error" title="Couldn't load customer review" message={message} />
      <SecondaryButton onClick={onRetry} disabled={isRetrying}>
        {isRetrying ? "Retrying…" : "Retry"}
      </SecondaryButton>
    </div>
  );
}

function firstErrorMessage(...queries: Array<{ error: unknown }>): string {
  for (const q of queries) {
    if (q.error instanceof Error) return q.error.message;
  }
  return "Unknown error";
}

function CustomerNotFound({ customerId }: { customerId: string }) {
  return (
    <div className="px-6 py-16 md:px-12 xl:px-[135px]">
      <h1 className="text-text-primary mb-2 text-2xl font-semibold">Customer not found</h1>
      <p className="text-text-secondary text-sm">
        No customer exists with id <code className="font-mono">{customerId}</code>.
      </p>
      <Link
        to="/internal/pipeline"
        className="text-primary hover:text-primary-hover mt-4 inline-block text-sm font-medium"
      >
        ← Back to pipeline
      </Link>
    </div>
  );
}
