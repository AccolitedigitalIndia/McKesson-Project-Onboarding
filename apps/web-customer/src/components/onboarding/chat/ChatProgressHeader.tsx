interface ChatProgressHeaderProps {
  practiceName: string;
  percentComplete: number;
  estimatedMinutes: number;
  contactName: string;
  /** When provided, replaces the "Est. ~N min remaining" text. */
  stepLabel?: string;
}

export function ChatProgressHeader({
  practiceName,
  percentComplete,
  estimatedMinutes,
  contactName,
  stepLabel,
}: ChatProgressHeaderProps) {
  return (
    <div className="border-border flex shrink-0 items-center gap-6 border-b bg-white px-8 py-3">
      <McKessonLogo />

      <div className="flex flex-1 flex-col gap-1">
        <p className="text-sm font-semibold text-gray-900">{practiceName} Paperwork Progress</p>
        <div className="flex items-center gap-3">
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-gray-100">
            <div
              className="bg-cta h-full rounded-full transition-all duration-500"
              style={{ width: `${percentComplete}%` }}
            />
          </div>
          <span className="shrink-0 text-xs text-gray-500">
            {percentComplete}% Complete · {stepLabel ?? `Est. ~${estimatedMinutes} min remaining`}
          </span>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <div className="bg-cta flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white">
          {contactName.charAt(0)}
        </div>
        <div className="flex flex-col">
          <span className="text-xs font-semibold text-gray-800">{contactName}</span>
          <span className="text-xs text-gray-500">McKesson Onboarding</span>
        </div>
      </div>
    </div>
  );
}

function McKessonLogo() {
  return (
    <div className="shrink-0">
      <span className="text-lg font-bold tracking-tight text-[#1B3A5C]">McKesson</span>
    </div>
  );
}
