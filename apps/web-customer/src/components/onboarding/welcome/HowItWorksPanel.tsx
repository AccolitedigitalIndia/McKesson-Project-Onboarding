import type { ReactNode } from "react";
import { SectionHeading } from "./SectionHeading";

function FormIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-border-light"
    >
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
      <line x1="16" y1="13" x2="8" y2="13" />
      <line x1="16" y1="17" x2="8" y2="17" />
      <polyline points="10 9 9 9 8 9" />
    </svg>
  );
}

function UploadIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-border-light"
    >
      <polyline points="16 16 12 12 8 16" />
      <line x1="12" y1="12" x2="12" y2="21" />
      <path d="M20.39 18.39A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.3" />
    </svg>
  );
}

function SignIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-border-light"
    >
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

function TrackIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-border-light"
    >
      <line x1="18" y1="20" x2="18" y2="10" />
      <line x1="12" y1="20" x2="12" y2="4" />
      <line x1="6" y1="20" x2="6" y2="14" />
    </svg>
  );
}

interface HowItWorksStep {
  stepNumber: number;
  icon: ReactNode;
  title: string;
  description: string;
  timeEstimate: string;
}

interface HowItWorksPanelProps {
  steps?: HowItWorksStep[];
}

const DEFAULT_STEPS: HowItWorksStep[] = [
  {
    stepNumber: 1,
    icon: <FormIcon />,
    title: "Answer Questions",
    description: "Tell us about your practice.",
    timeEstimate: "~10 min",
  },
  {
    stepNumber: 2,
    icon: <UploadIcon />,
    title: "Upload Documents",
    description: "Share your required documents.",
    timeEstimate: "~20 min",
  },
  {
    stepNumber: 3,
    icon: <SignIcon />,
    title: "Review & Sign",
    description: "Review your setup and confirm.",
    timeEstimate: "~5 min",
  },
  {
    stepNumber: 4,
    icon: <TrackIcon />,
    title: "Track Progress",
    description: "Monitor your onboarding status.",
    timeEstimate: "Ongoing",
  },
];

export function HowItWorksPanel({ steps = DEFAULT_STEPS }: HowItWorksPanelProps) {
  return (
    <section className="bg-surface px-[136px] py-[136px]">
      <SectionHeading
        title="How It Works"
        subtitle="A simple, guided process from start to finish. Answer a few questions, upload your documents, and track your progress in real time. We'll keep things moving forward."
      />

      <div className="mt-16 flex gap-8">
        {steps.map((step) => (
          <div
            key={step.stepNumber}
            className="bg-slate border-border-light rounded-card flex flex-1 flex-col gap-6 border p-6"
          >
            {/* Top row: icon + step badge */}
            <div className="flex items-start justify-between">
              <div className="bg-sidebar-gradient flex h-16 w-16 items-center justify-center rounded-[12px]">
                {step.icon}
              </div>
              <span className="bg-surface-header text-primary rounded-2xl px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em]">
                Step {step.stepNumber}
              </span>
            </div>

            {/* Content */}
            <div className="flex flex-col gap-1">
              <p className="text-sidebar-text text-2xl font-semibold">{step.title}</p>
              <p className="text-sidebar-muted text-sm font-medium">{step.description}</p>
            </div>

            {/* Time estimate */}
            <p className="text-sidebar-muted text-base font-medium">{step.timeEstimate}</p>
          </div>
        ))}
      </div>
    </section>
  );
}
