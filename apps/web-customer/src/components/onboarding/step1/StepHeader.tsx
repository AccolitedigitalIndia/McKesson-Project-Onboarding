export type ConfidenceLevel = "high" | "medium" | "low" | null;

interface StepHeaderProps {
  title?: string;
  subtitle?: string;
  confidenceScore: number | null | undefined;
  confidenceLabel: string | null | undefined;
  confidenceLevel?: ConfidenceLevel;
  isLoading: boolean;
  isError?: boolean;
}

const LEVEL_CHIP: Record<NonNullable<ConfidenceLevel>, string> = {
  high: "border-emerald-400/40 bg-emerald-500/20 text-emerald-200",
  medium: "border-amber-400/40 bg-amber-500/20 text-amber-200",
  low: "border-orange-400/40 bg-orange-500/20 text-orange-200",
};

export function StepHeader({
  title = "Verify Customer Data",
  subtitle = "Review and confirm automatically verified information before continuing.",
  confidenceScore,
  confidenceLabel,
  confidenceLevel,
  isLoading,
  isError,
}: StepHeaderProps) {
  const scoreText = isError
    ? "Unavailable"
    : confidenceScore != null
      ? `${Math.round(confidenceScore * 100)}%${confidenceLabel ? ` · ${confidenceLabel}` : ""}`
      : "Calculating…";

  const chipClass = confidenceLevel
    ? LEVEL_CHIP[confidenceLevel]
    : "border-white/30 bg-white/[0.08] text-white";

  return (
    <div className="bg-sidebar-gradient flex flex-col gap-6 px-6 py-8 lg:flex-row lg:items-center lg:gap-8 lg:px-[100px]">
      {/* Left: step label + title + description */}
      <div className="flex flex-col gap-1">
        <p className="text-xs font-normal uppercase tracking-[0.12em] text-white/70">Step 1 of 3</p>
        <h1 className="font-[Poppins] text-[22px] font-semibold leading-6 text-white">{title}</h1>
        <p className="text-sm text-white/70">{subtitle}</p>
      </div>

      {/* Divider — hidden on small screens */}
      <div className="bg-teal-accent mx-2 hidden h-[102px] w-px shrink-0 lg:block" />

      {/* Right: confidence badge */}
      <div className="flex flex-col gap-1">
        <p className="text-xs font-normal uppercase tracking-[0.12em] text-white/70">
          Verification confidence
        </p>
        {isLoading ? (
          <div className="h-6 w-32 animate-pulse rounded-full bg-white/20" />
        ) : (
          <span
            className={[
              "inline-block rounded-full border px-5 py-1 text-xs font-medium",
              chipClass,
            ].join(" ")}
          >
            {scoreText}
          </span>
        )}
        {confidenceLevel === "low" && !isLoading && (
          <p className="mt-1 text-xs text-orange-300">
            One or more verifications require attention — review below before continuing.
          </p>
        )}
      </div>
    </div>
  );
}
