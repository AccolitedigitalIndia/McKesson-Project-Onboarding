interface ReviewBottomNavProps {
  onSaveExit: () => void;
  onSubmit: () => void;
  submitEnabled: boolean;
  isBusy?: boolean;
}

export function ReviewBottomNav({
  onSaveExit,
  onSubmit,
  submitEnabled,
  isBusy = false,
}: ReviewBottomNavProps) {
  return (
    <div className="border-border flex shrink-0 items-center justify-between border-t bg-white px-8 py-3">
      <div className="flex items-center gap-1">
        <InactiveTab label="Upload Documents" />
        <ActiveTab label="Signatures" />
      </div>

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onSaveExit}
          className="rounded-full bg-[#1B3A5C] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#152e4a]"
        >
          Save and Exit
        </button>
        <button
          type="button"
          onClick={onSubmit}
          disabled={!submitEnabled || isBusy}
          className="bg-cta hover:bg-cta-hover rounded-full px-6 py-2.5 text-sm font-semibold text-white transition-colors disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isBusy ? "Submitting…" : "Submit"}
        </button>
      </div>
    </div>
  );
}

function ActiveTab({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-1.5 rounded-lg bg-gray-100 px-3 py-2">
      <SignIcon />
      <span className="text-sm font-semibold text-gray-900">{label}</span>
    </div>
  );
}

function InactiveTab({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-1.5 rounded-lg px-3 py-2">
      <span className="text-sm font-medium text-gray-500">{label}</span>
    </div>
  );
}

function SignIcon() {
  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z" />
    </svg>
  );
}
