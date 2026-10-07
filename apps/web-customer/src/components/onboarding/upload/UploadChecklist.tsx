interface UploadChecklistProps {
  documents: { id: string; title: string }[];
  uploadedIds: Set<string>;
}

export function UploadChecklist({ documents, uploadedIds }: UploadChecklistProps) {
  const pct = Math.round((uploadedIds.size / documents.length) * 100);
  const estMinutes = Math.max(1, 20 - uploadedIds.size * 2);

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <p className="text-sidebar-muted text-xs font-semibold uppercase tracking-widest">
          Step 2 of 3
        </p>
        <h2 className="text-sidebar-text text-2xl font-bold leading-tight">
          Ready to submit documents?
        </h2>
        <p className="text-sidebar-muted mt-1 text-sm">Complete in ~20 minutes</p>
      </div>

      <div className="flex flex-col gap-1">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/20">
          <div
            className="bg-cta h-full rounded-full transition-all duration-500"
            style={{ width: `${pct}%` }}
          />
        </div>
        <p className="text-sidebar-muted text-xs">
          {pct}% Complete · Est. ~{estMinutes} min remaining
        </p>
      </div>

      <ul className="flex flex-col gap-3">
        {documents.map((doc) => {
          const done = uploadedIds.has(doc.id);
          return (
            <li key={doc.id} className="flex items-center gap-3">
              <DocDot done={done} />
              <span
                className={["text-sidebar-text text-sm font-medium", done ? "opacity-70" : ""]
                  .filter(Boolean)
                  .join(" ")}
              >
                {doc.title}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function DocDot({ done }: { done: boolean }) {
  if (done) {
    return (
      <div className="bg-cta flex h-6 w-6 shrink-0 items-center justify-center rounded-full">
        <CheckIcon />
      </div>
    );
  }
  return <div className="h-6 w-6 shrink-0 rounded-full border-2 border-white/30 opacity-40" />;
}

function CheckIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="3"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-white"
    >
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}
