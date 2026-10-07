import type { ChatTopic } from "../../../utils/chatScript";

interface ChatTopicChecklistProps {
  topics: ChatTopic[];
  currentTopicIndex: number;
}

export function ChatTopicChecklist({ topics, currentTopicIndex }: ChatTopicChecklistProps) {
  const pct = Math.round((currentTopicIndex / topics.length) * 100);

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <p className="text-sidebar-muted text-xs font-semibold uppercase tracking-widest">
          Step 1 of 3
        </p>
        <h2 className="text-sidebar-text text-2xl font-bold leading-tight">
          Data Collection Questions
        </h2>
        <p className="text-sidebar-muted mt-1 text-sm">
          Accurately answering these questions now will expedite the process.
        </p>
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/20">
        <div
          className="bg-cta h-full rounded-full transition-all duration-500"
          style={{ width: `${pct}%` }}
        />
      </div>

      <ul className="flex flex-col gap-3">
        {topics.map((topic) => {
          const state =
            topic.index < currentTopicIndex
              ? "completed"
              : topic.index === currentTopicIndex
                ? "active"
                : "upcoming";

          return (
            <li key={topic.index} className="flex items-center gap-3">
              <TopicDot state={state} />
              <span
                className={[
                  "text-sidebar-text text-sm font-medium",
                  state === "completed" ? "opacity-70" : "",
                  state === "upcoming" ? "opacity-40" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
              >
                {topic.checklistLabel}
              </span>
              {state === "active" && (
                <span className="ml-auto rounded-full bg-white px-2.5 py-0.5 text-xs font-semibold text-gray-700">
                  Active
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function TopicDot({ state }: { state: "completed" | "active" | "upcoming" }) {
  if (state === "completed") {
    return (
      <div className="bg-cta flex h-6 w-6 shrink-0 items-center justify-center rounded-full">
        <CheckIcon />
      </div>
    );
  }
  if (state === "active") {
    return (
      <div className="border-cta bg-surface flex h-6 w-6 shrink-0 items-center justify-center rounded-full border-2" />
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
