import type { WfActionQueued } from "@mckesson/api-types";
import { useRetryAction, useWorkflowDetail } from "../../lib/wfConsoleApi";
import {
  Card,
  ConsoleButton,
  DataTable,
  MockTag,
  Muted,
  Problem,
  errorText,
  when24,
} from "./consoleParts";
import { ErrorPopup, SelectedCase } from "./LogParts";
import { shown, type Selection } from "./WorkflowDetailView";

function RetryAction({ action }: { action: WfActionQueued }) {
  const retry = useRetryAction();
  if (action.status !== "dead_letter") return null;
  return (
    <span>
      <ConsoleButton onClick={() => retry.mutate(action.action_id)} disabled={retry.isPending}>
        Retry
      </ConsoleButton>{" "}
      {retry.isSuccess ? <Muted>queued again</Muted> : null}
      {retry.isError ? <Problem>{errorText(retry.error)}</Problem> : null}
    </span>
  );
}

/** The actions the controller created for the onboarding chosen in the Workflows tab: what each is,
 *  the step it belongs to, who it goes to and how far it got. A dead-lettered one can be retried.
 *  The steps ticked in the Workflows tab filter the list. */
export function ActionRegisterTab({
  onboardingId,
  selected,
}: {
  onboardingId: string;
  selected: Selection;
}) {
  const detail = useWorkflowDetail(onboardingId === "" ? null : onboardingId);

  if (onboardingId === "") return <Muted>Pick a workflow in the Workflows tab.</Muted>;
  if (detail.isPending) return <Muted>Loading...</Muted>;
  if (detail.isError) return <Problem>{errorText(detail.error)}</Problem>;

  const d = detail.data;
  // A cancelled action (never sent, or its task cancelled) is not listed: it did nothing.
  const live = d.actions_queued.filter(
    (a) => a.status !== "cancelled" && !a.progress.toLowerCase().includes("cancelled"),
  );
  const queued = live.filter((a) => shown(selected, a.step));
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <SelectedCase selectedId={onboardingId} />
        <Muted>The steps chosen in the Workflows tab filter this list.</Muted>
      </div>
      <Card title="Action Register">
        {live.length === 0 ? (
          <Muted>No action has been created yet.</Muted>
        ) : queued.length === 0 ? (
          <Muted>No action for the selected steps.</Muted>
        ) : (
          <>
            {queued.some((a) => a.mock) ? (
              <div className="mb-2 rounded bg-red-100 p-2 text-sm">
                <b>Light red rows involve a mock. </b>
                Simulated, or standing in for an unconnected outside system. Hover the tag for why.
              </div>
            ) : null}
            <DataTable
              highlight
              flex={{ 2: "w-1/4", 3: "w-1/3" }}
              head={["Step", "Type", "Action", "Description", "Goes to", "Progress", "Created", ""]}
              rows={queued.map((a) => ({
                key: a.action_id,
                mock: a.mock !== null,
                cells: [
                  a.step ?? "",
                  a.action_type,
                  <span key="what" className="flex items-center">
                    <span className="min-w-0 truncate text-xs" title={a.what ?? ""}>
                      {a.what ?? ""}
                    </span>
                    <span className="shrink-0">
                      <MockTag why={a.mock} />
                    </span>
                  </span>,
                  <span key="description" title={a.description} className="block truncate text-xs">
                    {a.description}
                  </span>,
                  a.goes_to ?? "",
                  <span
                    key="progress"
                    title={`delivery status: ${a.status}`}
                    className="whitespace-nowrap text-xs"
                  >
                    {a.progress || a.status}
                    {a.status === "dead_letter" && a.error ? (
                      <>
                        {" "}
                        <ErrorPopup text={a.error} />
                      </>
                    ) : null}
                  </span>,
                  <span key="created" className="whitespace-nowrap text-xs">
                    {when24(a.created_at)}
                  </span>,
                  <RetryAction key="retry" action={a} />,
                ],
              }))}
            />
          </>
        )}
      </Card>
    </div>
  );
}
