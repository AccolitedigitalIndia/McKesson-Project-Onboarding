import { SectionCard, SectionCardHeader } from "../common";
import { CHANNEL_LABELS, type CommEntry } from "../../lib/internal/mockComms";

// M1.6 read-only chronological communications log. Entries are sorted
// newest-first by listComms() in mockComms.ts; this component renders.

interface CommLogProps {
  entries: CommEntry[];
}

export function CommLog({ entries }: CommLogProps) {
  return (
    <SectionCard>
      <SectionCardHeader title="Communications" helperLabel={`${entries.length} entries`} />
      {entries.length === 0 ? (
        <p className="text-text-secondary px-6 py-6 text-sm">
          No communications logged for this customer yet.
        </p>
      ) : (
        <ul className="divide-border divide-y">
          {entries.map((entry) => (
            <li key={entry.id} className="px-6 py-4">
              <CommEntryRow entry={entry} />
            </li>
          ))}
        </ul>
      )}
    </SectionCard>
  );
}

function CommEntryRow({ entry }: { entry: CommEntry }) {
  const isMckesson = entry.role === "mckesson";
  const isInternalNote = entry.channel === "note";
  return (
    <article aria-label={`${CHANNEL_LABELS[entry.channel]} from ${entry.author}`}>
      <header className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="text-text-primary text-sm font-semibold">{entry.author}</span>
          <span
            className={[
              "rounded px-2 py-0.5 text-xs font-medium",
              isMckesson ? "bg-primary-light text-primary" : "bg-surface-muted text-text-secondary",
            ].join(" ")}
          >
            {isMckesson ? "McKesson" : "Customer"}
          </span>
          <span className="text-text-secondary text-xs uppercase tracking-wide">
            {CHANNEL_LABELS[entry.channel]}
          </span>
        </div>
        <time dateTime={entry.sentAt} className="text-text-secondary text-xs">
          {formatDateTime(entry.sentAt)}
        </time>
      </header>
      <p
        className={[
          "text-text-primary text-sm leading-relaxed",
          isInternalNote ? "border-warning bg-warning-bg rounded border-l-2 px-3 py-2 italic" : "",
        ]
          .filter(Boolean)
          .join(" ")}
      >
        {entry.body}
      </p>
    </article>
  );
}

function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(iso));
}
