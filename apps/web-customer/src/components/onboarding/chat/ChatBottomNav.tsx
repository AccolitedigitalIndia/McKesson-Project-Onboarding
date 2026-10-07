import type { ReactNode } from "react";

interface ChatBottomNavProps {
  onSaveExit: () => void;
  continueEnabled: boolean;
  onContinue: () => void;
}

export function ChatBottomNav({ onSaveExit, continueEnabled, onContinue }: ChatBottomNavProps) {
  return (
    <div className="border-border flex shrink-0 items-center justify-between border-t bg-white px-8 py-3">
      <div className="flex items-center gap-1">
        <TabButton icon={<QuestionIcon />} label="Answer Questions" active />
        <TabButton icon={<UploadIcon />} label="Upload" />
        <TabButton icon={<SignatureIcon />} label="Signature" />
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
          disabled={!continueEnabled}
          className="bg-cta hover:bg-cta-hover rounded-full px-6 py-2.5 text-sm font-semibold text-white transition-colors disabled:cursor-not-allowed disabled:opacity-50"
        >
          Continue to Document Upload
        </button>
      </div>
    </div>
  );
}

function TabButton({
  icon,
  label,
  active = false,
}: {
  icon: ReactNode;
  label: string;
  active?: boolean;
}) {
  return (
    <button
      type="button"
      className={[
        "flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold transition-colors",
        active ? "bg-gray-100 text-gray-900" : "text-gray-500 hover:bg-gray-50 hover:text-gray-700",
      ].join(" ")}
    >
      {icon}
      {label}
    </button>
  );
}

function QuestionIcon() {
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
      <circle cx="12" cy="12" r="10" />
      <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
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

function SignatureIcon() {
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
      <path d="M3 17l4-4 4 4 4-6 4 2" />
      <line x1="3" y1="21" x2="21" y2="21" />
    </svg>
  );
}
