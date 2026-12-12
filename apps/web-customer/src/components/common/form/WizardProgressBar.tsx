import { DEMO_CUSTOMER_NAME } from "@mckesson/api-types";

interface WizardProgressBarProps {
  // 1-indexed position within the GDC sub-step sequence (1–totalSteps).
  // Distinct from SidebarStepper's currentStep (1 | 2 | 3) which tracks the
  // three main onboarding phases. This tracks position within a single phase.
  currentStep: number;
  totalSteps?: number;
  percentComplete: number;
  estimatedMinutes?: number;
  customerName?: string;
}

export function WizardProgressBar({
  currentStep,
  totalSteps = 8,
  percentComplete,
  estimatedMinutes,
  customerName = DEMO_CUSTOMER_NAME,
}: WizardProgressBarProps) {
  const safe = Number.isNaN(percentComplete) ? 0 : percentComplete;
  const clampedPercent = Math.round(Math.min(100, Math.max(0, safe)));

  return (
    <div className="flex w-full flex-col gap-1">
      <div className="flex items-center justify-between">
        <span className="text-slate text-sm font-semibold">{customerName} Paperwork Progress</span>
        <span className="text-text-secondary text-xs">
          {clampedPercent}% Complete
          {estimatedMinutes != null && <> &middot; Est. ~{estimatedMinutes} min remaining</>}
        </span>
      </div>

      <div
        role="progressbar"
        aria-valuenow={clampedPercent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Step ${currentStep} of ${totalSteps} — ${clampedPercent}% complete`}
        className="bg-border h-1.5 w-full overflow-hidden rounded-full"
      >
        <div
          className="bg-primary h-full rounded-full transition-all duration-300"
          style={{ width: `${clampedPercent}%` }}
        />
      </div>
    </div>
  );
}
