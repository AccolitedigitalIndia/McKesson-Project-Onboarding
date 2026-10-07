import { useState } from "react";
import { createRoute, Link } from "@tanstack/react-router";
import { Route as internalLayoutRoute } from "../__layout";
import { CommLog } from "../../../components/internal/CommLog";
import { NoteEntry } from "../../../components/internal/NoteEntry";
import { Banner, SecondaryButton } from "../../../components/common";
import { Skeleton } from "../../../components/common/Skeleton";
import { useCustomerQuery } from "../../../hooks/useOnboardingQueries";
import { ApiError } from "../../../services/onboardingApi";
import { listComms, type CommEntry } from "../../../lib/internal/mockComms";
import { ARCHETYPE_LABELS } from "../../../lib/internal/mockPipelineData";

// M1.6 — communications / notes sub-route. Renders the CommLog plus a
// NoteEntry form that appends to the in-memory mock store. Lives at
// /internal/customer/$customerId/comms; the parent detail page links here.

export const Route = createRoute({
  getParentRoute: () => internalLayoutRoute,
  path: "/customer/$customerId/comms",
  component: CustomerCommsPage,
});

function CustomerCommsPage() {
  const { customerId } = Route.useParams();
  const customerQuery = useCustomerQuery(customerId);

  const [entries, setEntries] = useState<CommEntry[]>(() => listComms(customerId));

  if (customerQuery.error instanceof ApiError && customerQuery.error.status === 404) {
    return <CustomerNotFound customerId={customerId} />;
  }

  return (
    <div className="px-6 py-8 md:px-12 xl:px-[135px]">
      {customerQuery.isLoading ? (
        <CommsHeaderSkeleton />
      ) : customerQuery.isError ? (
        <Banner
          variant="error"
          title="Couldn't load customer header"
          message={
            customerQuery.error instanceof Error ? customerQuery.error.message : "Unknown error"
          }
        />
      ) : customerQuery.data ? (
        <CommsHeader
          customerId={customerId}
          displayName={
            customerQuery.data.businessInfo.dba ?? customerQuery.data.businessInfo.legalName
          }
          archetypeLabel={ARCHETYPE_LABELS[customerQuery.data.archetype]}
        />
      ) : null}

      <div className="flex flex-col gap-6">
        <NoteEntry customerId={customerId} onSubmitted={() => setEntries(listComms(customerId))} />
        <CommLog entries={entries} />
      </div>

      {customerQuery.isError && (
        <div className="mt-4">
          <SecondaryButton
            onClick={() => customerQuery.refetch()}
            disabled={customerQuery.isRefetching}
          >
            {customerQuery.isRefetching ? "Retrying…" : "Retry"}
          </SecondaryButton>
        </div>
      )}
    </div>
  );
}

interface CommsHeaderProps {
  customerId: string;
  displayName: string;
  archetypeLabel: string;
}

function CommsHeader({ customerId, displayName, archetypeLabel }: CommsHeaderProps) {
  return (
    <header className="mb-6 flex flex-col gap-1">
      <p className="text-text-secondary text-[10px] font-normal uppercase tracking-[1.4px]">
        <Link to="/internal/pipeline" className="hover:text-primary">
          Command Center · Pipeline
        </Link>{" "}
        /{" "}
        <Link
          to="/internal/customer/$customerId"
          params={{ customerId }}
          className="hover:text-primary"
        >
          {displayName}
        </Link>{" "}
        / Communications
      </p>
      <h1 className="text-text-primary text-2xl font-semibold leading-tight">
        {displayName} — Communications
      </h1>
      <p className="text-text-secondary text-sm">
        {archetypeLabel} · Chronological log of messages and internal notes between the McKesson
        team and the customer.
      </p>
    </header>
  );
}

function CommsHeaderSkeleton() {
  return (
    <div role="status" aria-label="Loading customer header" className="mb-6 flex flex-col gap-2">
      <Skeleton width="180px" height="0.625rem" />
      <Skeleton width="320px" height="1.75rem" />
      <Skeleton width="480px" height="0.875rem" />
    </div>
  );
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
