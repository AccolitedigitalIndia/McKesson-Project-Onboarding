import { useState } from "react";
import { useAccess } from "../../lib/useAccess";
import {
  ConsoleError,
  ConsoleSubjectContext,
  isNotEnabled,
  isRefused,
  isUnauthorized,
  useWorkflows,
} from "../../lib/wfConsoleApi";
import { InternalTopNav } from "../InternalTopNav";
import { ActionRegisterTab } from "./ActionRegisterTab";
import { BusyOverlay } from "./BusyOverlay";
import { ConfiguratorTab } from "./ConfiguratorTab";
import { ConsoleReadme } from "./ConsoleReadme";
import { ConsoleTabs, panelId, tabId, type TabKey } from "./ConsoleTabs";
import { useConsoleSession } from "./useConsoleSession";
import { InboxTab, OutboxTab } from "./LogTabs";
import { StartTab } from "./StartTab";
import { WorkflowsTab } from "./WorkflowsTab";
import { Card, ConsoleButton, Muted, errorText } from "./consoleParts";

/** The reference of the error envelope, for support to find the log line by. */
const referenceOf = (error: unknown): string | undefined =>
  error instanceof ConsoleError ? error.reference : undefined;

/** Where the console is off (the BFF or the runner answers 404), or refused: say so plainly. */
function Unavailable({ error }: { error: unknown }) {
  const refused = isRefused(error);
  const reference = referenceOf(error);
  return (
    <Card title="Workflow Test Console">
      <div role="alert">
        {isNotEnabled(error) ? (
          <Muted>
            The Workflow Test Console is not enabled in this environment. It runs only where the
            staff BFF has <code>WF_RUNNER_UI=true</code> and the runner has{" "}
            <code>WORKER_CONSOLE_API=true</code>, and the BFF serves it at <code>/wfr</code>{" "}
            (development and QA).
          </Muted>
        ) : isUnauthorized(error) ? (
          <Muted>Your session has ended. Taking you to sign in again.</Muted>
        ) : refused ? (
          <Muted>Your account may not use the Workflow Test Console.</Muted>
        ) : (
          <Muted>{`The runner could not be reached: ${errorText(error)}`}</Muted>
        )}
        {reference !== undefined && !isNotEnabled(error) && !isUnauthorized(error) ? (
          <Muted>{`Reference: ${reference}`}</Muted>
        ) : null}
      </div>
    </Card>
  );
}

/** The Workflow Test Console: a development screen that starts onboardings, shows where each
 *  stands and fires events at them, through the staff BFF's proxy to the workflow runner.
 *  Every console query is keyed by the signed-in person (the subject given below), so one
 *  person's cached rows are never reachable by another. */
export function ConsolePage() {
  const subject = useAccess().data?.email ?? "";
  return (
    <ConsoleSubjectContext.Provider value={subject}>
      <ConsoleScreen />
    </ConsoleSubjectContext.Provider>
  );
}

function ConsoleScreen() {
  const [tab, setTab] = useState<TabKey>("workflows");
  const [selectedId, setSelectedId] = useState("");
  // The steps ticked in the Workflows tab also filter the Action Register: they belong to one
  // onboarding, so another onboarding starts unfiltered.
  const [stepChoice, setStepChoice] = useState<{ id: string; steps: ReadonlySet<string> }>({
    id: "",
    steps: new Set(),
  });
  const selectedSteps: ReadonlySet<string> =
    stepChoice.id === selectedId ? stepChoice.steps : new Set();
  // The first call doubles as the check that the console is switched on.
  const probe = useWorkflows(false);
  useConsoleSession();
  // Off (404), refused (403) or signed out (401) hides the console; any other failure (a network
  // blip, a 5xx) keeps the tabs, with a retry.
  const blocked =
    probe.isError &&
    (isNotEnabled(probe.error) || isUnauthorized(probe.error) || isRefused(probe.error));
  const probeReference = probe.isError ? referenceOf(probe.error) : undefined;

  return (
    <div className="flex min-h-screen flex-col">
      <InternalTopNav />
      <BusyOverlay />
      <main className="text-slate mx-auto w-full max-w-7xl flex-1 px-6 py-8">
        <h1 className="text-2xl font-semibold">Workflow Test Console</h1>
        <p className="text-error-text mb-4 text-sm">
          For development and testing only. It sends real events to the workflow runner.
        </p>
        {blocked ? (
          <Unavailable error={probe.error} />
        ) : (
          <>
            {probe.isError ? (
              <div role="alert" className="mb-4 flex flex-wrap items-center gap-3">
                <Muted>{`The runner could not be reached: ${errorText(probe.error)}`}</Muted>
                {probeReference !== undefined ? (
                  <Muted>{`Reference: ${probeReference}`}</Muted>
                ) : null}
                <ConsoleButton onClick={() => void probe.refetch()}>Try again</ConsoleButton>
              </div>
            ) : null}
            <ConsoleTabs tab={tab} onChange={setTab} />
            <div role="tabpanel" id={panelId(tab)} aria-labelledby={tabId(tab)} tabIndex={0}>
              {tab === "readme" ? <ConsoleReadme /> : null}
              {tab === "workflows" ? (
                <WorkflowsTab
                  selectedId={selectedId}
                  onSelect={setSelectedId}
                  selectedSteps={selectedSteps}
                  onSelectSteps={(steps) => setStepChoice({ id: selectedId, steps })}
                />
              ) : null}
              {tab === "actions" ? (
                <ActionRegisterTab onboardingId={selectedId} selected={selectedSteps} />
              ) : null}
              {tab === "start" ? (
                <StartTab
                  onStarted={(id) => {
                    setSelectedId(id);
                    setTab("workflows");
                  }}
                />
              ) : null}
              {tab === "inbox" ? <InboxTab selectedId={selectedId} /> : null}
              {tab === "outbox" ? <OutboxTab selectedId={selectedId} /> : null}
              {tab === "configurator" ? <ConfiguratorTab /> : null}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
