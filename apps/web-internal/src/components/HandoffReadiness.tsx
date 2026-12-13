import type { FunctionStatus, HandoffFunction, HandoffReadiness } from "@mckesson/api-types";
import { useHandoffReadiness } from "../lib/staffApi";

// Handoff readiness: the milestones each function needs, as the workflow progresses. The status of
// each function and the "next" marker come from the worker (computed from the case's facts); this
// only shows them.

const STATUS_LABEL: Record<FunctionStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  complete: "Complete",
};

export function HandoffReadinessPanel({ onboardingId }: { onboardingId: string }) {
  const { data, isPending, isError } = useHandoffReadiness(onboardingId);
  if (isPending) return <p className="text-sm text-slate-500">Loading handoff readiness…</p>;
  if (isError) return <p className="text-sm text-red-700">Handoff readiness is not available.</p>;
  return <HandoffReadinessView readiness={data} />;
}

export function HandoffReadinessView({ readiness }: { readiness: HandoffReadiness }) {
  return (
    <section aria-labelledby="handoff-readiness" className="rounded-3xl bg-sky-50 p-6">
      <h2 id="handoff-readiness" className="text-2xl font-bold text-slate-900">
        Handoff readiness
      </h2>
      <p className="mt-2 text-slate-600">Milestones each function needs. The next one is marked.</p>
      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
        {readiness.functions.map((fn) => (
          <FunctionCard key={fn.key} fn={fn} />
        ))}
      </div>
    </section>
  );
}

function FunctionCard({ fn }: { fn: HandoffFunction }) {
  return (
    <div className="rounded-2xl bg-white p-6">
      <h3 className="text-xl font-bold text-slate-900">{fn.label}</h3>
      <p className="mt-3 text-sm text-slate-600">
        <span className="mr-2 rounded-full bg-slate-100 px-3 py-1 font-medium text-slate-800">
          {STATUS_LABEL[fn.status]}
        </span>
        {fn.done_count} of {fn.total} complete
      </p>
      <ul className="mt-4 space-y-2">
        {fn.milestones.map((m) => (
          <li
            key={m.key}
            className={
              m.done ? "text-slate-900" : m.next ? "font-semibold text-sky-800" : "text-slate-500"
            }
          >
            <span aria-hidden="true" className="mr-2">
              {m.done ? "✓" : m.next ? "◷" : "○"}
            </span>
            {m.label}
          </li>
        ))}
      </ul>
    </div>
  );
}
