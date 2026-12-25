import type { HandoffReadiness, WfTask, WfWorkflowDetail } from "@mckesson/api-types";
import { useEffect, useState } from "react";
import { cancelCasePayload, playEventPayload, playableEvents } from "../../lib/consolePayloads";
import {
  isNotEnabled,
  useHandoffMilestones,
  useMoveTime,
  useOnboardingTasks,
  useTrashCase,
  useUploadDocument,
  useWorkflowDetail,
} from "../../lib/wfConsoleApi";
import { stepWithSubSteps, tabStepSelected } from "../../lib/consoleStepGroups";
import { STANDING_TEXT, fileFor, teamDocumentRows } from "../../lib/consoleDocuments";
import { signingRows } from "../../lib/consoleSigning";
import { outsideEventStates, tabEventLabel } from "../../lib/consoleEventLabels";
import { groupByRole, inStepOrder } from "../../lib/consoleTaskOrder";
import { roleBoxNote, roleLabel } from "../../lib/consoleRoles";
import { FastForwardBar } from "./FastForwardBar";
import { PayloadEditorDialog } from "./PayloadEditorDialog";
import { TaskRow } from "./TaskRow";
import {
  Card,
  ConsoleButton,
  DataTable,
  EventTag,
  Muted,
  Problem,
  Tag,
  errorText,
  when,
} from "./consoleParts";

const FUNCTION_STATUS: Record<string, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  complete: "Complete",
};

const DOCUMENT_STATUS: Record<string, string> = {
  missing: "missing: an upload task was asked for",
  scanning: "uploaded, waiting for the scan",
  infected: "failed the virus scan: upload again",
  checking: "scanned clean, being checked",
  failed: "the check failed: a person reviews it",
  verified: "verified",
};

const MOVE_DAYS = [1, 2, 3, 8, 15, 30];

export type Selection = ReadonlySet<string>;
export const shown = (selected: Selection, step: string | null) =>
  selected.size === 0 || (step !== null && selected.has(step));
const anyShown = (selected: Selection, steps: string[]) =>
  selected.size === 0 || steps.some((s) => selected.has(s));

function CaseStateCard({ detail }: { detail: WfWorkflowDetail }) {
  const trash = useTrashCase("trash");
  const restore = useTrashCase("restore");
  // The payload is built when the dialog opens, once: its dedupe key must not change on re-render.
  const [cancelPayload, setCancelPayload] = useState<object | null>(null);
  const failed = trash.error ?? restore.error;
  return (
    <Card title="Case state" collapsible>
      <div>
        Status: <b>{detail.status}</b> &nbsp; Owning team: <b>{detail.owning_tenant}</b>
      </div>
      <Muted>
        Started {when(detail.started_at)}
        {detail.completed_at ? ` | finished ${when(detail.completed_at)}` : ""}
      </Muted>
      {detail.trashed_at ? (
        <div className="mt-2">
          <Muted>In the trash since {when(detail.trashed_at)}. Nothing was deleted.</Muted>
          <ConsoleButton onClick={() => restore.mutate(detail.onboarding_id)}>
            Restore from the trash
          </ConsoleButton>
        </div>
      ) : detail.status === "cancelled" ? (
        <div className="mt-2">
          <ConsoleButton
            title="Hides the case from the list. Its data stays; use Show trashed to see it again"
            onClick={() => trash.mutate(detail.onboarding_id)}
          >
            Move to trash
          </ConsoleButton>
        </div>
      ) : null}
      {!["cancelled", "complete"].includes(detail.status) ? (
        <div className="mt-2">
          <ConsoleButton
            title="Fires command_center.onboarding.cancelled for this onboarding"
            onClick={() => setCancelPayload(cancelCasePayload(detail.onboarding_id))}
          >
            Cancel the case...
          </ConsoleButton>{" "}
          <EventTag type="command_center.onboarding.cancelled" />
        </div>
      ) : null}
      {failed ? <Problem>{errorText(failed)}</Problem> : null}
      {cancelPayload ? (
        <PayloadEditorDialog
          open
          title="Cancel the case"
          payload={cancelPayload}
          onClose={() => setCancelPayload(null)}
        />
      ) : null}
    </Card>
  );
}

function StepsCard({
  detail,
  selected,
  onSelect,
}: {
  detail: WfWorkflowDetail;
  selected: Selection;
  onSelect: (next: Set<string>) => void;
}) {
  const instances = detail.step_instances;
  if (instances.length === 0) {
    return (
      <Card title="Steps started">
        <Muted>No step has been started.</Muted>
      </Card>
    );
  }
  const codes = instances.map((s) => s.code);
  const toggle = (code: string, on: boolean) => {
    const next = new Set(selected);
    for (const c of stepWithSubSteps(code, codes)) {
      if (on) next.add(c);
      else next.delete(c);
    }
    onSelect(next);
  };
  return (
    <Card title="Steps started">
      <Muted>
        {selected.size > 0 ? (
          <>
            Showing only the {selected.size} selected step{selected.size === 1 ? "" : "s"} below:{" "}
            {[...selected].sort().join(", ")}{" "}
            <ConsoleButton onClick={() => onSelect(new Set())}>Clear</ConsoleButton>
          </>
        ) : (
          "Tick one or more steps to show only what belongs to them in the sections below (nothing ticked: everything)."
        )}
      </Muted>
      {instances.some((s) => s.mocks.length > 0) ? (
        <div className="my-1 rounded bg-red-100 p-1 text-sm">
          <b>Light red rows involve a mock. </b>Simulated, or standing in for an unconnected outside
          system. Hover the tag for why.
        </div>
      ) : null}
      <DataTable
        highlight
        head={[
          <input
            key="all"
            type="checkbox"
            aria-label="Select every step"
            checked={selected.size === codes.length}
            onChange={(event) => onSelect(event.target.checked ? new Set(codes) : new Set())}
          />,
          "Step",
          "Name",
          "Status",
          "Run",
          "Mocks",
          "Started",
          "Done",
        ]}
        rows={instances.map((s) => ({
          key: `${s.code}-${s.run_no}`,
          mock: s.mocks.length > 0,
          cells: [
            <input
              key="pick"
              type="checkbox"
              aria-label={`Show only ${s.code}`}
              checked={selected.has(s.code)}
              onChange={(event) => toggle(s.code, event.target.checked)}
            />,
            s.code,
            s.name,
            s.status.replace("_", " "),
            s.run_no,
            s.mocks.length > 0 ? (
              <Tag title={s.mocks.join("\n")}>{`mock x${s.mocks.length}`}</Tag>
            ) : (
              ""
            ),
            when(s.started_at),
            when(s.done_at),
          ],
        }))}
      />
    </Card>
  );
}

function TimersCard({ detail }: { detail: WfWorkflowDetail }) {
  const move = useMoveTime();
  // A cancelled event (a restarted step cancelled it before it was due) did nothing: not listed.
  const events = detail.scheduled_events.filter((t) => t.status !== "cancelled");
  if (events.length === 0) return null;
  return (
    <Card title="Scheduled events">
      {
        <>
          <Muted>
            Time is not a trigger. These events arrive at their due time through the same door as
            every other event, and the controller responds to them.
          </Muted>
          <DataTable
            head={["Event", "Scheduled by", "Due", "Status"]}
            rows={events.map((t, index) => ({
              key: `${t.event_type}-${index}`,
              cells: [
                <EventTag key="e" type={t.event_type} />,
                t.scheduled_by ?? "",
                when(t.due_at),
                t.status === "delivered" ? `arrived ${when(t.delivered_at)}` : "waiting",
              ],
            }))}
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Muted>Dev only: as if time had passed</Muted>
            {MOVE_DAYS.map((days) => (
              <ConsoleButton
                key={days}
                disabled={move.isPending}
                title={`Pulls every waiting event of this onboarding ${days} day(s) closer and delivers the ones that are due`}
                onClick={() => move.mutate({ onboardingId: detail.onboarding_id, days })}
              >
                {`+${days} day${days > 1 ? "s" : ""}`}
              </ConsoleButton>
            ))}
          </div>
          {move.error ? <Problem>{errorText(move.error)}</Problem> : null}
        </>
      }
    </Card>
  );
}

function PlayEventCard({ detail, selected }: { detail: WfWorkflowDetail; selected: Selection }) {
  const offers = playableEvents(detail.expected_events, selected);
  const upload = useUploadDocument();
  const docRows = teamDocumentRows(detail.facts).filter(
    // A document that passed (or was not asked for yet) has nothing left to play: it is not listed.
    (r) => shown(selected, r.doc.step) && r.standing !== "passed" && r.standing !== "not_asked",
  );
  const openTasks = useOnboardingTasks(detail.onboarding_id).data ?? [];
  // The documents of an open signing packet (S42, S45) that are still to sign: one row each, as the page plays them.
  const signRows = signingRows(detail.facts, openTasks).filter((r) => shown(selected, r.step));
  const states = outsideEventStates(detail.expected_events.map((e) => e.event_type)).filter((s) =>
    tabStepSelected(selected, s.tabStep),
  );
  const stepNames = new Map(detail.step_instances.map((s) => [s.code, s.name]));
  const stepLabel = (codes: string[]) =>
    [...new Set(codes)].map((c) => `${c} ${stepNames.get(c) ?? ""}`.trim()).join(", ");
  // The payload is built when the dialog opens, once: its dedupe key must not change on re-render.
  const [playing, setPlaying] = useState<{ title: string; payload: object } | null>(null);
  if (offers.length === 0 && docRows.length === 0 && signRows.length === 0) return null;
  return (
    <Card title="Play an event">
      <div className="mb-2 flex flex-wrap gap-2" data-testid="outside-event-states">
        {states.map((s) => (
          <span
            key={s.eventType}
            className={`rounded px-2 py-0.5 text-xs ${s.ready ? "bg-green-100 font-semibold text-green-800" : "bg-slate-100 text-slate-500"}`}
          >
            {s.label}: {s.ready ? "ready to fire" : `not ready (waits for Step ${s.tabStep})`}
          </span>
        ))}
      </div>
      {docRows.length > 0 ? (
        <div className="mb-2" data-testid="document-events">
          <Muted>
            Document uploaded (event portal.document.uploaded): the validation of a team&apos;s
            document. The validation is SIMULATED. The validation service is unavailable: the engine
            retries and raises an alert. No task, nobody reviews the document (this outcome is not
            simulated here).
          </Muted>
          {docRows.map(({ doc, standing }) => {
            const ready = standing === "waiting" || standing === "failed";
            const send = (passes: boolean) =>
              upload.mutate({
                onboardingId: detail.onboarding_id,
                documentType: doc.documentType,
                fileName: fileFor(doc.documentType, passes),
              });
            return (
              <div key={doc.documentType} className="mt-1 flex flex-wrap items-center gap-2">
                <span className="rounded bg-slate-100 px-1 text-xs font-semibold">{doc.step}</span>
                <b>{doc.name}</b>
                <span className="text-sm">{STANDING_TEXT[standing]}</span>
                <ConsoleButton disabled={!ready || upload.isPending} onClick={() => send(true)}>
                  All validations pass
                </ConsoleButton>
                <ConsoleButton disabled={!ready || upload.isPending} onClick={() => send(false)}>
                  A validation fails: the member can upload again
                </ConsoleButton>
              </div>
            );
          })}
          {upload.error ? <Problem>{errorText(upload.error)}</Problem> : null}
        </div>
      ) : null}
      {signRows.length > 0 ? (
        <div className="mb-2" data-testid="signing-events">
          <Muted>
            DocuSign signature (event docusign.signature.checked): one document per signing request.
            The signature is SIMULATED: the signed document comes in and the simulated DocuSign
            check confirms it with the webhook.
          </Muted>
          {signRows.map((row) => (
            <div key={row.documentType} className="mt-1 flex flex-wrap items-center gap-2">
              <span className="rounded bg-slate-100 px-1 text-xs font-semibold">{row.step}</span>
              <b>{row.name}</b>
              <ConsoleButton
                disabled={upload.isPending}
                onClick={() =>
                  upload.mutate({
                    onboardingId: detail.onboarding_id,
                    documentType: row.documentType,
                    fileName: fileFor(row.documentType, true),
                  })
                }
              >
                Signed: DocuSign confirms it
              </ConsoleButton>
            </div>
          ))}
          {upload.error && docRows.length === 0 ? (
            <Problem>{errorText(upload.error)}</Problem>
          ) : null}
        </div>
      ) : null}
      {offers.length > 0 ? (
        <>
          <Muted>
            Dev only: an event from an outside system that a started step is waiting for, sent to
            this onboarding as if that system had sent it. You can edit the payload before it is
            fired.
          </Muted>
          <div className="mt-2 flex flex-wrap gap-2">
            {offers.map((o) => (
              <button
                key={`${o.event_type}-${o.status ?? ""}`}
                type="button"
                title={`${o.description ?? ""}\nWaited for by: ${o.for_steps.join(", ")} (${o.for_needs.join("; ")})`}
                onClick={() =>
                  setPlaying({
                    title: o.event_type + (o.status ? ` (${o.status})` : ""),
                    payload: playEventPayload(detail.onboarding_id, o),
                  })
                }
                className="border-slate-40 rounded border bg-white px-2 py-1 text-sm"
              >
                <span className="mr-1 rounded bg-slate-100 px-1 text-xs font-semibold">
                  {stepLabel(o.for_steps)}
                </span>
                <span className="mr-1 rounded bg-green-100 px-1 text-xs font-semibold text-green-800">
                  ready to fire
                </span>
                {tabEventLabel(o.event_type) ? (
                  <b className="mr-1">{tabEventLabel(o.event_type)}: </b>
                ) : null}
                <EventTag type={o.event_type} />
                {o.status ? ` (${o.status})` : ""}
              </button>
            ))}
          </div>
        </>
      ) : null}
      {playing ? (
        <PayloadEditorDialog
          open
          title={playing.title}
          payload={playing.payload}
          onClose={() => setPlaying(null)}
        />
      ) : null}
    </Card>
  );
}

function DocumentsCard({ detail, selected }: { detail: WfWorkflowDetail; selected: Selection }) {
  const needed = detail.required_documents.filter((d) => anyShown(selected, d.needed_by));
  if (needed.length === 0) return null;
  return (
    <Card title="Documents the started steps need">
      <Muted>
        Which documents come from the step. The upload, the scan and the check are SIMULATED.
      </Muted>
      <DataTable
        head={["Document", "Needed by", "Where it stands"]}
        rows={needed.map((d) => ({
          key: d.key,
          cells: [
            <b key="n">{d.name}</b>,
            d.needed_by.join(", "),
            DOCUMENT_STATUS[d.status] ?? d.status,
          ],
        }))}
      />
    </Card>
  );
}

function TasksCards({
  tenantCode,
  onboardingId,
  tasks,
  selected,
  facts,
}: {
  facts: Readonly<Record<string, boolean>>;
  onboardingId: string;
  tenantCode: string;
  tasks: { data?: WfTask[]; error: unknown; isPending: boolean };
  selected: Selection;
}) {
  if (tasks.error) {
    return (
      <Card title="User's Queue">
        <Problem>{errorText(tasks.error)}</Problem>
      </Card>
    );
  }
  const all = tasks.data ?? [];
  const visible = inStepOrder(all.filter((t) => shown(selected, t.step)));
  const standings = new Map(teamDocumentRows(facts).map((r) => [r.doc.step, r]));
  const people = visible.filter((t) => !t.simulated);
  const systems = visible.filter((t) => t.simulated);
  return (
    <>
      {tasks.isPending || people.length > 0 ? (
        <Card title="User's Queue">
          {tasks.isPending ? (
            <Muted>Loading...</Muted>
          ) : (
            groupByRole(people).map((g) => (
              <div
                key={g.role ?? "none"}
                className="border-slate-40 mb-2 rounded border-l-4 pl-2"
                data-testid="role-box"
              >
                <div className="font-semibold">
                  {roleLabel(g.role)}
                  {g.tasks[0]?.user_type ? `, ${g.tasks[0].user_type}` : ""}
                  {roleBoxNote(g.role) ? (
                    <span className="text-slate-80 ml-1 text-sm font-normal">
                      ({roleBoxNote(g.role)})
                    </span>
                  ) : null}
                </div>
                {g.tasks.map((t) => (
                  <div key={t.task_id}>
                    <TaskRow onboardingId={onboardingId} tenantCode={tenantCode} task={t} />
                    {t.step && standings.has(t.step) ? (
                      <Muted>
                        Document ({standings.get(t.step)!.doc.name}):{" "}
                        {STANDING_TEXT[standings.get(t.step)!.standing]}
                      </Muted>
                    ) : null}
                  </div>
                ))}
              </div>
            ))
          )}
        </Card>
      ) : null}
      {systems.length > 0 ? (
        <Card title="Needs your choice">
          {systems.map((t) => (
            <TaskRow key={t.task_id} onboardingId={onboardingId} tenantCode={tenantCode} task={t} />
          ))}
        </Card>
      ) : null}
    </>
  );
}

function HandoffCard({ query }: { query: { data?: HandoffReadiness; error: unknown } }) {
  if (query.error) {
    return (
      <Card title="Handoff readiness">
        <Problem>Could not load the milestones: {errorText(query.error)}</Problem>
      </Card>
    );
  }
  const functions = query.data?.functions ?? [];
  if (functions.length === 0) return null;
  return (
    <Card title="Handoff readiness">
      <Muted>Milestones each function needs. The next one is marked.</Muted>
      {functions.map((f) => (
        <div key={f.key} className="mt-2">
          <h3 className="font-semibold">{f.label}</h3>
          <div>
            <Tag>{FUNCTION_STATUS[f.status] ?? f.status}</Tag>
            <span className="text-slate-80 text-sm">{` ${f.done_count} of ${f.total} complete`}</span>
          </div>
          {f.milestones.map((m) => (
            <div
              key={m.key}
              className={
                m.done ? "text-slate-80 text-sm" : m.next ? "text-sm font-semibold" : "text-sm"
              }
            >
              <span aria-hidden="true">{m.done ? "\u2713" : m.next ? "\u25F7" : "\u25CB"}</span>{" "}
              {m.label}
            </div>
          ))}
        </div>
      ))}
    </Card>
  );
}

/** One onboarding: where it stands, and what can be done to move it on. */
export function WorkflowDetailView({
  onboardingId,
  selected: chosen,
  onSelect,
  onGone,
}: {
  onboardingId: string;
  /** The steps shown. The page can hold them so the Action Register tab follows the same choice;
   *  without them the view keeps its own. */
  selected?: Selection;
  onSelect?: (next: Selection) => void;
  /** The onboarding is gone (trashed, restored elsewhere or the database was reset): the page
   *  clears its choice. */
  onGone?: () => void;
}) {
  const detail = useWorkflowDetail(onboardingId);
  const tasks = useOnboardingTasks(onboardingId);
  const milestones = useHandoffMilestones(onboardingId);
  const [own, setOwn] = useState<Selection>(new Set());
  const selected = chosen ?? own;
  const setSelected = onSelect ?? setOwn;

  // A 404 on one onboarding means it is gone, not that the console is off (the list proved that).
  const gone = detail.isError && isNotEnabled(detail.error);
  useEffect(() => {
    if (gone) onGone?.();
  }, [gone, onGone]);

  if (detail.isPending) return <Muted>Loading...</Muted>;
  if (gone) return <Muted>This onboarding is no longer available.</Muted>;
  if (detail.isError) return <Problem>{errorText(detail.error)}</Problem>;
  const d = detail.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <div>
        <FastForwardBar detail={d} />
        <CaseStateCard detail={d} />
        <StepsCard detail={d} selected={selected} onSelect={setSelected} />
        <TasksCards
          onboardingId={d.onboarding_id}
          tenantCode={d.tenant_code}
          tasks={tasks}
          selected={selected}
          facts={d.facts}
        />
        <TimersCard detail={d} />
        <PlayEventCard detail={d} selected={selected} />
        <DocumentsCard detail={d} selected={selected} />
      </div>
      <aside>
        <HandoffCard query={milestones} />
      </aside>
    </div>
  );
}
