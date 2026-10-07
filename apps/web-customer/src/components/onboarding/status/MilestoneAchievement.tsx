interface MilestoneAchievementProps {
  title: string;
  description?: string;
  date?: string;
  /**
   * When true (default), uses role="status" so assistive technologies announce
   * the milestone on conditional mount. Set to false when rendering inside a
   * historical feed where static content should not trigger a live-region
   * announcement on every page visit.
   */
  announce?: boolean;
  className?: string;
}

export function MilestoneAchievement({
  title,
  description,
  date,
  announce = true,
  className,
}: MilestoneAchievementProps) {
  return (
    <div
      role={announce ? "status" : "region"}
      aria-label={announce ? undefined : title}
      className={[
        "rounded-card border-success bg-success-bg flex items-start gap-4 border p-6",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <TrophyIcon />

      <div className="flex flex-col gap-1">
        <p className="text-success-text text-lg font-semibold">{title}</p>
        {description && <p className="text-success-text text-sm">{description}</p>}
        {date && (
          <p className="text-success-text mt-1 text-xs font-medium uppercase tracking-wide opacity-70">
            {date}
          </p>
        )}
      </div>
    </div>
  );
}

function TrophyIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-success mt-0.5 h-6 w-6 shrink-0"
    >
      <path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6" />
      <path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18" />
      <path d="M4 22h16" />
      <path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22" />
      <path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22" />
      <path d="M18 2H6v7a6 6 0 0 0 12 0V2Z" />
    </svg>
  );
}
