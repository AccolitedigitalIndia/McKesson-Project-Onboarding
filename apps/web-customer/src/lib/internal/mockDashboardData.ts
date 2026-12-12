import type { Archetype } from "@mckesson/api-types";

// Figma-sourced demo values (frame 376:5321 "Dashboard - 0"). Replaced by live
// data once I1 service layer wires GET /pipeline/metrics (post-PoC).

export type MetricCardKind = "stat" | "list";
export type MetricCardVariant = "default" | "alert";

export type MetricCardIcon = "pipeline" | "warning" | "workload" | "revenue";

interface MetricCardBase {
  id: string;
  eyebrow: string;
  icon: MetricCardIcon;
  variant?: MetricCardVariant;
  /**
   * Optional href wires the whole card as a nav target. Narrowed to the
   * currently-registered internal route literals so TanStack `<Link to>` can
   * type-check; extend the union as new internal routes land.
   */
  href?: "/internal/pipeline";
}

export interface StatMetricCard extends MetricCardBase {
  kind: "stat";
  value: string;
  title: string;
  subtitle: string;
}

export interface ListMetricCard extends MetricCardBase {
  kind: "list";
  items: Array<{ label: string; value: string | number }>;
}

export type MetricCard = StatMetricCard | ListMetricCard;

export interface DashboardUser {
  name: string;
  role: string;
  archetypeFocus?: Archetype;
}

export interface DashboardData {
  user: DashboardUser;
  pageTitle: string;
  aiBanner: string;
  metrics: MetricCard[];
}

export const MOCK_DASHBOARD: DashboardData = {
  user: {
    name: "Tiffany Ritz",
    role: "Onboarding Specialist",
  },
  pageTitle: "Onboarding Pipeline: Revenue Accelerator",
  aiBanner:
    "AI Smart-Sort: 3 'Onesie-Twosie' accounts moved to Auto-Cycle lane (Non-GPO contingent) to maximize bandwidth",
  metrics: [
    {
      id: "pipeline-health",
      kind: "stat",
      eyebrow: "Pipeline Health",
      icon: "pipeline",
      // Static "5" matches the seeded fixture count in customers.json.
      // Wiring this to useCustomers() lives in a follow-up; M1.3 keeps the
      // dashboard route off the network.
      value: "5",
      title: "Total Customers in Queue",
      subtitle: "7 Strategic Accounts",
      href: "/internal/pipeline",
    },
    {
      id: "sla-alerts",
      kind: "stat",
      eyebrow: "SLA Alerts",
      icon: "warning",
      variant: "alert",
      value: "7",
      title: "Practices Beyond SLA",
      subtitle: "Management by Exception",
      // TODO: add ?filter=sla once the pipeline route accepts a search-param
      // schema and PipelineTable reads an initial filter from it. Today the
      // route ignores the query string, so the suffix was cosmetic.
      href: "/internal/pipeline",
    },
    {
      id: "workload",
      kind: "list",
      eyebrow: "Workload Distribution",
      icon: "workload",
      items: [
        { label: "Underwriting", value: 9 },
        { label: "MDM", value: 15 },
        { label: "GPO Enrollment", value: 9 },
      ],
    },
    {
      id: "revenue-velocity",
      kind: "stat",
      eyebrow: "Revenue Velocity",
      icon: "revenue",
      value: "$152.5M",
      title: "Total Pipeline Value",
      subtitle: "Potential Annual Revenue",
    },
  ],
};
