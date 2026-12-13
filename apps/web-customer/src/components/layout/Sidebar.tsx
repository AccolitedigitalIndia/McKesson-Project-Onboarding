import type { ReactNode } from "react";
import { DEMO_CUSTOMER_NAME } from "@mckesson/api-types";
import { SidebarStepper } from "../onboarding/SidebarStepper";
import { SparkleIcon } from "../icons/SparkleIcon";

interface SidebarProps {
  currentStep?: 1 | 2 | 3;
  practiceName?: string;
  phaseLabel?: string;
  onBack?: () => void;
  children?: ReactNode;
}

export function Sidebar({
  currentStep = 1,
  practiceName = DEMO_CUSTOMER_NAME,
  phaseLabel = "Project Initiation",
  onBack,
  children,
}: SidebarProps) {
  // w-[505px]: Figma frame width for the sidebar panel — off-grid, not a 4px multiple.
  // Hidden below lg: (1024px) — the main content area fills the full width on tablet/mobile.
  return (
    <aside className="bg-sidebar-gradient hidden w-[505px] shrink-0 flex-col gap-8 px-10 py-10 lg:flex">
      {onBack && (
        <button
          type="button"
          onClick={onBack}
          className="text-sidebar-muted hover:text-sidebar-text flex w-fit items-center gap-1.5 text-sm font-medium transition-colors duration-150"
        >
          <ChevronLeftIcon />
          Back
        </button>
      )}

      {/* Practice name + phase label */}
      <div className="flex flex-col gap-2">
        <p className="text-sidebar-text text-xl font-semibold">{practiceName}</p>
        <span className="text-sidebar-muted rounded-badge w-fit border border-white/20 px-2.5 py-0.5 text-xs font-medium uppercase tracking-wide">
          {phaseLabel}
        </span>
      </div>

      {/* Powered by Mack AI badge */}
      <div className="bg-mack-badge-bg border-cta rounded-badge flex w-fit items-center gap-1.5 border px-3 py-1.5">
        <SparkleIcon />
        <span className="text-sidebar-text text-xs font-medium">Powered by Mack AI</span>
      </div>

      {/* Step content */}
      <SidebarStepper currentStep={currentStep} />

      {/* Slot for AIInsightCard (U1.3) */}
      {children && <div className="mt-auto">{children}</div>}
    </aside>
  );
}

function ChevronLeftIcon() {
  return (
    /* H1: aria-hidden + focusable="false" — decorative icon inside labelled button */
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
    >
      <path d="M15 18l-6-6 6-6" />
    </svg>
  );
}
