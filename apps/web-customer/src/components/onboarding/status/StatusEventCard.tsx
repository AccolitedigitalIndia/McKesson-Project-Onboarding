import type { StatusEvent } from "@mckesson/api-types";
import { StatusIndicator } from "../../common/StatusIndicator";

export type { StatusEvent };

interface StatusEventCardProps {
  event: StatusEvent;
  className?: string;
}

export function StatusEventCard({ event, className }: StatusEventCardProps) {
  return (
    <div
      className={[
        "bg-surface border-surface-accent flex flex-col gap-2 rounded-[20px] border p-4",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <div
        className="text-slate flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide"
        aria-label={`${event.date} at ${event.time}`}
      >
        <span aria-hidden="true">{event.date}</span>
        <span aria-hidden="true">|</span>
        <span aria-hidden="true">{event.time}</span>
      </div>

      <div className="flex items-end justify-between gap-3">
        <p className="text-text-primary text-base">{event.message}</p>
        {event.status && (
          <div className="shrink-0">
            <StatusIndicator status={event.status} />
          </div>
        )}
      </div>
    </div>
  );
}
