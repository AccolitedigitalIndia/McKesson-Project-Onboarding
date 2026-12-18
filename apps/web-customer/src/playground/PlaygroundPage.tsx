// Customer portal playground. Same pattern as the internal dashboard playground: a slim dark bar
// with a "Viewing as" dropdown, then the real portal. No sign-in or account screens; the portal
// opens on Welcome (primary contact) or My tasks (every other role).

import { FEATURES } from "./flags";
import { PERSONAS } from "./data/personas";
import { PortalView } from "./portal/PortalView";
import { PlaygroundProvider, usePlayground } from "./state";
import type { Scenarios } from "./types";

const SCENARIOS: { key: keyof Scenarios; label: string }[] = [
  { key: "teamAdded", label: "Team already added" },
  { key: "returning", label: "Returning customer" },
  { key: "rejectedDoc", label: "Voided check turned back" },
  { key: "wrongDoc", label: "Uploads are the wrong document" },
  { key: "envelopeResent", label: "Envelope re-sent" },
  { key: "accountReady", label: "Account number and HIN issued" },
];

const FOCUS_WHITE =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white";

function PlaygroundBar() {
  const { s, goPersona, setScenario, reset } = usePlayground();
  return (
    <div
      role="region"
      aria-label="Playground controls"
      className="flex flex-wrap items-center gap-x-5 gap-y-1 bg-[#1b1b1b] px-6 py-2 text-xs text-white lg:px-20"
    >
      <span className="rounded bg-white/15 px-1.5 py-0.5 font-semibold uppercase tracking-wider">
        Playground
      </span>
      <label className="flex min-h-11 w-full min-w-0 items-center gap-2 sm:w-auto">
        Viewing as:
        <select
          value={s.personaIdx}
          onChange={(e) => goPersona(Number(e.target.value))}
          className={`text-mck-navy-100 min-h-9 min-w-0 flex-1 rounded bg-white px-2 py-1 sm:flex-none ${FOCUS_WHITE}`}
        >
          {PERSONAS.map((p, i) => (
            <option key={p.id} value={i}>
              {p.name}, {p.role}
            </option>
          ))}
        </select>
      </label>
      {SCENARIOS.map((sc) => (
        <label key={sc.key} className="flex min-h-11 cursor-pointer items-center gap-2">
          <input
            type="checkbox"
            checked={s.scenarios[sc.key]}
            onChange={(e) => setScenario(sc.key, e.target.checked)}
            className="size-4"
          />
          {sc.label}
        </label>
      ))}
      <button
        type="button"
        onClick={reset}
        className={`min-h-11 cursor-pointer rounded px-2 underline underline-offset-2 ${FOCUS_WHITE}`}
      >
        Reset demo
      </button>
      {FEATURES.nonPilotForms && <span>CSMP, DUA, PCD and HealthMart forms: on</span>}
    </div>
  );
}

export function PlaygroundPage() {
  return (
    <PlaygroundProvider>
      <PlaygroundBar />
      <PortalView />
    </PlaygroundProvider>
  );
}
