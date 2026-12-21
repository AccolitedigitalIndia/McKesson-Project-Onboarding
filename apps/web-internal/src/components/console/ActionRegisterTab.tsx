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
  when,
} from "./consoleParts";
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
  const queued = d.actions_queued.filter((a) => shown(selected, a.step));
  return (
    <div>
      <Muted>
        Onboarding {d.opportunity_id}. The steps chosen in the Workflows tab filter this list.
      </Muted>
      <Card title="Action Register">
        {d.actions_queued.length === 0 ? (
          <Muted>No action has been created yet.</Muted>
        ) : queued.length === 0 ? (
          <Muted>No action for the selected steps.</Muted>
        ) : (
          <>
            {queued.some((a) => a.mock) ? (
              <div className="mb-2 rounded bg-purple-50 p-2 text-sm">
                <b>Purple rows involve a mock. </b>
                The action is simulated, or a task stands in for an outside system that is not
                connected. Hover the tag to see why.
              </div>
            ) : null}
            <DataTable
              highlight
              head={["Step", "Type", "Action", "Description", "Goes to", "Progress", "Created", ""]}
              rows={queued.map((a) => ({
                key: a.action_id,
                mock: a.mock !== null,
                cells: [
                  a.step ?? "",
                  a.action_type,
                  <span key="what">
                    <b>{a.what ?? ""}</b> <MockTag why={a.mock} />
                  </span>,
                  a.description,
                  a.goes_to ?? "",
                  <span key="progress" title={`delivery status: ${a.status}`}>
                    {(a.progress || a.status) +
                      (a.status === "dead_letter" && a.error ? ` (${a.error})` : "")}
                  </span>,
                  when(a.created_at),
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
