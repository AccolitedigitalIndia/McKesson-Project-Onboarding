interface UploadBottomNavProps {
  onSaveExit: () => void;
  onContinue: () => void;
  continueEnabled: boolean;
  isBusy?: boolean;
}

export function UploadBottomNav({
  onSaveExit,
  onContinue,
  continueEnabled,
  isBusy = false,
}: UploadBottomNavProps) {
  return (
    <div className="border-border flex shrink-0 items-center justify-between border-t bg-white px-8 py-3">
      <div className="flex items-center gap-1">
        <ActiveTab label="Upload Documents" />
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
          onClick={onContinue}
          disabled={!continueEnabled || isBusy}
          className="bg-cta hover:bg-cta-hover rounded-full px-6 py-2.5 text-sm font-semibold text-white transition-colors disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isBusy ? "Saving…" : "Continue to Review and Sign"}
        </button>
      </div>
    </div>
  );
}

function ActiveTab({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-1.5 rounded-lg bg-gray-100 px-3 py-2">
      <UploadIcon />
      <span className="text-sm font-semibold text-gray-900">{label}</span>
    </div>
  );
}

function UploadIcon() {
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
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
      <polyline points="17 8 12 3 7 8" />
      <line x1="12" y1="3" x2="12" y2="15" />
    </svg>
  );
}
