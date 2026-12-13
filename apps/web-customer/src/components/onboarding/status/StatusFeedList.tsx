import type { StatusEvent } from "@mckesson/api-types";
import { StatusEventCard } from "./StatusEventCard";

export type { StatusEvent };

interface StatusFeedListProps {
  events?: StatusEvent[];
  emptyTitle?: string;
  emptyMessage?: string;
  className?: string;
}

export function StatusFeedList({
  events = [],
  emptyTitle = "No updates yet",
  emptyMessage = "Check back soon for onboarding progress.",
  className,
}: StatusFeedListProps) {
  if (events.length === 0) {
    return (
      <div
        className={[
          "text-text-secondary flex flex-col items-center justify-center gap-2 py-12",
          className,
        ]
          .filter(Boolean)
          .join(" ")}
      >
        <InboxIcon />
        <p className="text-sm font-medium">{emptyTitle}</p>
        <p className="text-xs">{emptyMessage}</p>
      </div>
    );
  }

  return (
    <ul className={["flex flex-col gap-3", className].filter(Boolean).join(" ")}>
      {events.map((event) => (
        <li key={event.id}>
          <StatusEventCard event={event} />
        </li>
      ))}
    </ul>
  );
}

function InboxIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-8 w-8 opacity-40"
    >
      <polyline points="22 12 16 12 14 15 10 15 8 12 2 12" />
      <path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" />
    </svg>
  );
}
