import { createRoute, Link } from "@tanstack/react-router";
import { Route as internalLayoutRoute } from "./__layout";
import { DashboardHero } from "../../components/internal/DashboardHero";
import { MOCK_DASHBOARD } from "../../lib/internal/mockDashboardData";

// Static "5" matches the seeded fixture count in customers.json. Wiring this
// to useCustomers() lives in a follow-up; the dashboard route stays off the
// network for now.
const PIPELINE_COUNT = 5;

// Post-PoC: replace MOCK_DASHBOARD with a TanStack Query call against
// I1's service layer (GET /pipeline/metrics).

export const Route = createRoute({
  getParentRoute: () => internalLayoutRoute,
  path: "/dashboard",
  component: DashboardPage,
});

function DashboardPage() {
  const data = MOCK_DASHBOARD;
  const dateLabel = new Intl.DateTimeFormat("en-US", {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
  }).format(new Date());

  return (
    <div className="flex flex-col">
      <DashboardHero data={data} dateLabel={dateLabel} />

      {/* Quick actions / navigation — bridges to M1.3 (pipeline) + M1.4 (detail).
          Lives in the light-beige content area below the navy hero. */}
      <section aria-label="Quick actions" className="px-6 py-8 md:px-12 xl:px-[135px]">
        <h2 className="text-text-primary mb-4 text-lg font-semibold">Quick actions</h2>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <QuickActionCard
            title="View customer pipeline"
            description={`See all ${PIPELINE_COUNT} onboarding customers, filter by status.`}
            to="/internal/pipeline"
          />
          <QuickActionCard
            title="Review customers"
            description="Drill into a single customer's submitted data, documents, and AI insights."
            href="/internal/customers"
            disabled
          />
        </div>
      </section>
    </div>
  );
}

type QuickActionCardProps =
  | { title: string; description: string; to: string; href?: never; disabled?: never }
  | { title: string; description: string; href: string; to?: never; disabled: true };

function QuickActionCard(props: QuickActionCardProps) {
  // TODO(U1.2): replace this inline card with <SectionCard> + <PrimaryButton>
  // once U1.2 shared components ship. Shape intentionally mirrors those
  // primitives so the refactor is mechanical.
  const body = (
    <>
      <p className="text-text-primary group-hover:text-primary text-base font-semibold transition-colors duration-150">
        {props.title} →
      </p>
      <p className="text-text-secondary text-sm leading-relaxed">{props.description}</p>
    </>
  );
  const className =
    "bg-surface rounded-card border-border hover:border-primary group flex flex-col gap-2 border p-6 transition-colors duration-150";

  if (props.disabled) {
    return (
      <a
        href={props.href}
        onClick={(e) => e.preventDefault()}
        aria-disabled="true"
        className={className}
      >
        {body}
      </a>
    );
  }
  return (
    <Link to={props.to} className={className}>
      {body}
    </Link>
  );
}
