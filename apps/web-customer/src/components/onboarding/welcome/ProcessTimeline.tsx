import { SectionHeading } from "./SectionHeading";

interface ProcessStep {
  id: string;
  title: string;
  subtitle: string;
  duration?: string;
  status?: "pending" | "in-progress" | "complete";
}

interface ProcessTimelineProps {
  steps?: ProcessStep[];
  introText?: string;
}

const DEFAULT_STEPS: ProcessStep[] = [
  {
    id: "credit-review",
    title: "Credit Review",
    subtitle: "Financial verification",
    duration: "2–3 business days",
  },
  {
    id: "dea-verification",
    title: "DEA Verification",
    subtitle: "License & accreditation",
    duration: "1–2 business days",
  },
  {
    id: "account-setup",
    title: "Account Setup",
    subtitle: "System provisioning",
    duration: "1 business day",
  },
  { id: "go-live", title: "Go-Live", subtitle: "Activation & onboarding", duration: "Same day" },
];

const DEFAULT_INTRO =
  "Once your documents are submitted, our team moves quickly. Here's what to expect and when.";

export function ProcessTimeline({
  steps = DEFAULT_STEPS,
  introText = DEFAULT_INTRO,
}: ProcessTimelineProps) {
  return (
    <section className="px-[136px] py-[80px]">
      <div className="flex items-center gap-[30px]">
        {/* Left col */}
        <div className="w-[370px] shrink-0">
          <SectionHeading title="Here's What Happens Next" />
          {introText && <p className="text-text-hint mt-4 text-lg">{introText}</p>}
        </div>

        {/* Right col */}
        <div className="rounded-card border-border-light bg-surface-header flex flex-1 flex-col gap-2 border p-6">
          {steps.map((step) => (
            <ProcessCard key={step.id} step={step} />
          ))}
        </div>
      </div>
    </section>
  );
}

function ProcessCard({ step }: { step: ProcessStep }) {
  return (
    <div className="border-border-light bg-surface flex items-center justify-between rounded-2xl border px-6 py-5">
      {/* Col 1: title + subtitle */}
      <div className="w-40">
        <p className="text-text-primary text-base font-semibold">{step.title}</p>
        <p className="text-text-secondary text-sm">{step.subtitle}</p>
      </div>

      {/* Col 2: duration */}
      {step.duration && (
        <div className="flex w-36 items-center gap-2.5">
          <ClockIcon />
          <span className="text-text-hint text-sm">{step.duration}</span>
        </div>
      )}

      {/* Status tag */}
      <div className="w-[120px]">
        <StatusBadge status={step.status ?? "pending"} />
      </div>
    </div>
  );
}

function StatusBadge({ status }: { status: NonNullable<ProcessStep["status"]> }) {
  const label =
    status === "in-progress" ? "In Progress" : status === "complete" ? "Complete" : "Pending";
  return (
    <span className="text-slate bg-surface-neutral inline-block rounded-2xl px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em]">
      {label}
    </span>
  );
}

function ClockIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-slate shrink-0"
    >
      <circle cx="12" cy="12" r="10" />
      <polyline points="12 6 12 12 16 14" />
    </svg>
  );
}
