import { SparkleIcon } from "../../icons/SparkleIcon";

interface ChatInputProps {
  disabled?: boolean;
}

export function ChatInput({ disabled = true }: ChatInputProps) {
  return (
    <div className="flex items-center rounded-full border border-[#B6E2FA] bg-white/80 px-4 py-3">
      <input
        type="text"
        disabled={disabled}
        placeholder="Ask Mack"
        className="flex-1 bg-transparent text-sm text-gray-400 outline-none placeholder:text-gray-400 disabled:cursor-not-allowed"
      />
      <button
        type="button"
        disabled={disabled}
        className="text-cta ml-2 shrink-0 disabled:cursor-not-allowed disabled:opacity-40"
        aria-label="Send message"
      >
        <SparkleIcon />
      </button>
    </div>
  );
}
