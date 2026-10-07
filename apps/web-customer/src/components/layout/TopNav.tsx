interface TopNavProps {
  onSaveAndExit?: () => void;
}

export function TopNav({ onSaveAndExit }: TopNavProps) {
  // px-[135px]: Figma layout_JL8FR4 specifies padding 0px 135px — off-grid, not a 4px multiple
  return (
    <header className="bg-surface border-border flex h-20 shrink-0 items-center justify-between border-b px-[135px]">
      <img src="/mckesson-logo.svg" alt="McKesson" height={22} className="h-[22px] w-auto" />

      {/* Right controls */}
      <div className="flex items-center gap-4">
        {onSaveAndExit && (
          <button
            type="button"
            onClick={onSaveAndExit}
            className="text-text-secondary hover:text-text-primary border-border rounded-button border px-4 py-1.5 text-sm font-medium transition-colors duration-150"
          >
            Save & Exit
          </button>
        )}

        <button
          type="button"
          aria-label="Notifications"
          className="text-text-secondary hover:text-text-primary cursor-pointer transition-colors duration-150"
        >
          <BellIcon />
        </button>

        <button
          type="button"
          aria-label="User menu: Amit Patel"
          className="rounded-badge bg-primary text-cta-text flex h-9 w-9 cursor-pointer select-none items-center justify-center text-sm font-semibold"
        >
          AP
        </button>
      </div>
    </header>
  );
}

function BellIcon() {
  return (
    // H1: aria-hidden + focusable="false" — decorative SVG inside labelled button
    <svg
      aria-hidden="true"
      focusable="false"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 0 1-3.46 0" />
    </svg>
  );
}
