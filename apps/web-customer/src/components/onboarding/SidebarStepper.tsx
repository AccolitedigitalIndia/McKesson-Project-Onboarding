interface SidebarStepperProps {
  currentStep: 1 | 2 | 3;
  // Index of the active sub-section within the current step.
  // Defaults to 0 (first section); wired up by F1 once sub-step navigation exists.
  currentSection?: number;
}

type StepState = "completed" | "active" | "upcoming";

const STEP_SECTIONS: Record<1 | 2 | 3, string[]> = {
  1: ["Business information", "Regulatory verification"],
  2: ["Financial documentation", "Regulatory verification"],
  3: ["Journey summary", "Communication setup", "Review & send"],
};

function getStepState(stepId: 1 | 2 | 3, currentStep: 1 | 2 | 3): StepState {
  if (stepId < currentStep) return "completed";
  if (stepId === currentStep) return "active";
  return "upcoming";
}

const STEPS = [
  { id: 1 as const, title: "Verify Information" },
  { id: 2 as const, title: "Configure Requirements" },
  { id: 3 as const, title: "Review & Send" },
];

export function SidebarStepper({ currentStep, currentSection = 0 }: SidebarStepperProps) {
  return (
    <div className="flex flex-col">
      {STEPS.map((step, idx) => {
        const state = getStepState(step.id, currentStep);
        const isLast = idx === STEPS.length - 1;
        const sections = STEP_SECTIONS[step.id];

        return (
          <div key={step.id} className="flex gap-4">
            {/* Track: dot + connector line */}
            <div className="flex flex-col items-center">
              <StepDot state={state} stepNumber={step.id} />
              {!isLast && (
                <div
                  className={["mt-1 w-px flex-1", state === "completed" ? "bg-cta" : "bg-white/20"]
                    .filter(Boolean)
                    .join(" ")}
                />
              )}
            </div>

            {/* Content */}
            <div className={isLast ? "pb-0" : "pb-8"}>
              {/* Step title */}
              {/* M1: <p> not <h2> — sidebar mounts before <main> in DOM; an <h2> here
                  would precede the page's <h1>, violating heading order (WCAG 1.3.1). */}
              <p
                className={[
                  "text-base font-semibold leading-snug",
                  state === "active" ? "text-sidebar-text" : "",
                  state === "completed" ? "text-sidebar-text opacity-70" : "",
                  state === "upcoming" ? "text-sidebar-text opacity-40" : "",
                ].join(" ")}
              >
                {step.title}
              </p>

              {/* Sub-sections — only shown for active step */}
              {state === "active" && (
                <ul className="mt-3 flex flex-col gap-1">
                  {sections.map((section, sIdx) => {
                    const isCurrent = sIdx === currentSection;
                    return (
                      <li key={section}>
                        {isCurrent ? (
                          <div className="bg-surface rounded-badge flex items-center gap-2 px-3 py-1.5">
                            <span className="text-text-primary text-sm font-semibold">
                              {section}
                            </span>
                          </div>
                        ) : (
                          <div className="flex items-center gap-2 px-3 py-1.5 opacity-[0.56]">
                            <span className="text-sidebar-text text-sm font-medium">{section}</span>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function StepDot({ state, stepNumber }: { state: StepState; stepNumber: number }) {
  if (state === "completed") {
    return (
      <div className="bg-cta flex h-7 w-7 shrink-0 items-center justify-center rounded-full">
        <CheckIcon />
      </div>
    );
  }

  if (state === "active") {
    return (
      <div className="border-cta bg-surface flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2">
        <span className="text-text-primary text-xs font-bold">{stepNumber}</span>
      </div>
    );
  }

  // upcoming
  return (
    <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 border-white/30 opacity-40">
      <span className="text-sidebar-text text-xs font-bold">{stepNumber}</span>
    </div>
  );
}

function CheckIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="3"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-white"
    >
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}
