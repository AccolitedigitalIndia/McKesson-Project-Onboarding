import { useMemo } from "react";
import { createRoute } from "@tanstack/react-router";
import { Route as internalLayoutRoute } from "./__layout";
import { PipelineTable } from "../../components/internal/PipelineTable";
import { Banner } from "../../components/common";
import { useCustomers } from "../../hooks/onboarding/useCustomers";
import { toPipelineCustomer } from "../../lib/internal/pipelineOverlay";

export const Route = createRoute({
  getParentRoute: () => internalLayoutRoute,
  path: "/pipeline",
  component: PipelinePage,
});

function PipelinePage() {
  const { data, isLoading, isError, error, refetch, isRefetching } = useCustomers();

  const customers = useMemo(() => (data ?? []).map(toPipelineCustomer), [data]);

  return (
    <div className="px-6 py-8 md:px-12 xl:px-[135px]">
      <header className="mb-6 flex flex-col gap-1">
        <p className="text-text-secondary text-[10px] font-normal uppercase tracking-[1.4px]">
          Command Center
        </p>
        <h1 className="text-text-primary text-2xl font-semibold leading-tight">
          Customer Pipeline
        </h1>
        <p className="text-text-secondary text-sm">
          All onboarding customers. Filter by status; click a customer to open their review view.
        </p>
      </header>

      {isError ? (
        <div className="flex flex-col gap-3">
          <Banner
            variant="error"
            title="Couldn't load customer pipeline"
            message={error instanceof Error ? error.message : "Unknown error"}
          />
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isRefetching}
            className="bg-primary rounded-input self-start px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60"
          >
            {isRefetching ? "Retrying…" : "Retry"}
          </button>
        </div>
      ) : isLoading ? (
        <PipelineTableSkeleton />
      ) : (
        <PipelineTable customers={customers} />
      )}
    </div>
  );
}

function PipelineTableSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading pipeline"
      className="bg-surface rounded-card border-border animate-pulse overflow-hidden border"
    >
      <div className="bg-slate h-12" />
      <div className="flex flex-col gap-px">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="bg-surface h-16" />
        ))}
      </div>
    </div>
  );
}
