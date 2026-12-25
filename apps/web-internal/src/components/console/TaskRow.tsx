import { roleLabel } from "../../lib/consoleRoles";
import type { WfAnswerOption, WfTask } from "@mckesson/api-types";
import { useState } from "react";
import { hinSample, lookupAnswerSample } from "../../lib/consolePayloads";
import { useApproveTask, useStaffWithRole, useUploadDocument } from "../../lib/wfConsoleApi";
import { ConsoleButton, EventTag, Tag, errorText, inputClass } from "./consoleParts";

const label = (field: string) => field.replace(/_/g, " ");

// A 404 on a task: it is gone (its onboarding was removed, or the database was reset).
function failure(error: unknown): string {
  const status = (error as { status?: number }).status;
  return status === 404
    ? "This task no longer exists (its onboarding was removed or the database was reset). Refresh the list."
    : errorText(error);
}

function contextLine(context: Record<string, unknown>): string {
  return Object.entries(context)
    .map(
      ([key, value]) =>
        `${key}: ${typeof value === "object" ? JSON.stringify(value) : String(value)}`,
    )
    .join(" | ");
}

/** Typed values, one box for each name: a number or a data field the answer records. */
function Boxes({
  names,
  placeholder,
  values,
  onChange,
}: {
  names: string[];
  placeholder: (name: string) => string;
  values: Record<string, string>;
  onChange: (name: string, value: string) => void;
}) {
  return (
    <>
      {names.map((name) => (
        <input
          key={name}
          aria-label={placeholder(name)}
          placeholder={placeholder(name)}
          value={values[name] ?? ""}
          onChange={(event) => onChange(name, event.target.value)}
          className={inputClass + " mr-2 w-44"}
        />
      ))}
    </>
  );
}

/** One open task: a person's task or a choice a simulated outside system waits for. */
/** The tag the playback page gives an open item: TBD, TBD-UI (the UI team) or FOR-DEV (the dev team). */
function openItemTag(note: string): string {
  return /^(TBD-UI|FOR-DEV|TBD)\n/.exec(note)?.[1] ?? "TBD";
}

export function TaskRow({
  onboardingId,
  tenantCode = "",
  task,
}: {
  onboardingId: string;
  tenantCode?: string;
  task: WfTask;
}) {
  const approve = useApproveTask();
  const upload = useUploadDocument();
  const [message, setMessage] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");
  const [chosen, setChosen] = useState<string>("");
  const [ids, setIds] = useState<Record<string, string>>({});
  const [vals, setVals] = useState<Record<string, string>>({});
  const [owner, setOwner] = useState("");
  const [note, setNote] = useState("");
  const [showPayload, setShowPayload] = useState(false);
  const [dataText, setDataText] = useState("");

  const options = task.answer_options;
  const option: WfAnswerOption | undefined = options.find((o) => o.status === chosen);
  const documentType = task.context["Document type"];
  const isUpload =
    task.role === "primary" && task.user_type === "external" && typeof documentType === "string";
  const staff = useStaffWithRole(option?.ask_owner ? (option.owner_role ?? null) : null);
  const busy = approve.isPending || upload.isPending;

  async function doUpload() {
    if (!fileName.trim()) {
      setMessage(
        "Type a file name first (a name with 'bad' fails the check, 'virus' fails the scan).",
      );
      return;
    }
    try {
      const done = await upload.mutateAsync({
        onboardingId,
        documentType: String(documentType),
        fileName: fileName.trim(),
      });
      setMessage(`Uploaded version ${done.version_no}, scan ${done.scan}.`);
    } catch (error) {
      setMessage(failure(error));
    }
  }

  // The identifiers and data fields the answer (or the plain approval) asks for, all required.
  function collect(
    askIds: string[],
    askValues: string[],
  ): { identifiers: Record<string, string>; values: Record<string, string> } | string {
    const identifiers: Record<string, string> = {};
    for (const type of askIds) {
      const value = (ids[type] ?? "").trim();
      if (!value) return `Enter the ${type.toUpperCase()} first.`;
      identifiers[type] = value;
    }
    const values: Record<string, string> = {};
    for (const field of askValues) {
      const value = (vals[field] ?? "").trim();
      if (!value) return `Enter the ${label(field)} first.`;
      values[field] = value;
    }
    return { identifiers, values };
  }

  async function submit(answer: WfAnswerOption | undefined) {
    const asked = collect(
      answer ? answer.ask_identifiers : task.asks_identifiers,
      answer ? answer.ask_values : task.asks_values,
    );
    if (typeof asked === "string") return setMessage(asked);
    // a lookup answered by a person: the data the system returned, a JSON object (optional)
    let received: Record<string, unknown> | undefined;
    if (answer?.ask_data && dataText.trim()) {
      try {
        const parsed: unknown = JSON.parse(dataText);
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed))
          throw new Error();
        received = parsed as Record<string, unknown>;
      } catch {
        return setMessage('The data received must be a JSON object, for example {"name": "..."}.');
      }
    }
    if (answer?.ask_owner && !owner) return setMessage("Pick the owner first.");
    if (answer?.requires_note && !note.trim())
      return setMessage("A reason is required for this answer.");
    try {
      const done = await approve.mutateAsync({
        taskId: task.task_id,
        ...(answer ? { answer: answer.status } : {}),
        ...asked,
        ...(answer?.ask_data && received
          ? { values: { ...asked.values, [answer.ask_data]: received } }
          : {}),
        ...(answer?.ask_owner ? { ownerUserUid: owner } : {}),
        ...(answer?.requires_note ? { note: note.trim() } : {}),
      });
      setMessage(
        answer
          ? `Answered ${answer.label}.${done.event ? ` The event was ${done.event.status}` : ""}`
          : `Approved.${done.event ? ` ${task.completion_event_type ?? ""} ${done.event.status}` : ""}`,
      );
    } catch (error) {
      setMessage(failure(error));
    }
  }

  const hint = isUpload
    ? "Uploading completes this task"
    : options.length > 0
      ? task.simulated
        ? "Stands in for an outside system (set WORKER_ADAPTERS=simulated for it to answer itself). Your answer raises the task's event."
        : "Choose what to do: the choice decides what happens next."
      : task.simulated
        ? "Stands in for an outside system (set WORKER_ADAPTERS=simulated for no task). Approving records that it was done."
        : task.completion_event_type
          ? "Approving raises its completion event."
          : "Approving raises no event";

  // beside each button that raises the task's completion event: which event it is
  const completionEvent = task.completion_event_type ? (
    <EventTag type={task.completion_event_type} />
  ) : null;

  return (
    <div className="border-slate-10 mb-3 border-b pb-3">
      {task.open_question ? (
        <div role="alert" className="text-error-text mb-1 whitespace-pre-line text-sm">
          <b>{openItemTag(task.open_question)}: </b>
          {task.open_question.replace(/^(TBD-UI|FOR-DEV|TBD)\n/, "")}
        </div>
      ) : null}
      <div>
        <b>{task.title}</b> {task.simulated ? <Tag>outside system (simulated)</Tag> : null}
        <Tag>{`Role: ${roleLabel(task.role)}${task.user_type ? `, ${task.user_type}` : ""}`}</Tag>
        {task.step ? <Tag>{task.step}</Tag> : null}{" "}
        <button
          type="button"
          aria-expanded={showPayload}
          onClick={() => setShowPayload((shown) => !shown)}
          className="border-slate-40 text-slate ml-1 rounded border bg-white px-2 py-0.5 text-xs"
        >
          {showPayload ? "Hide payload" : "Payload"}
        </button>
      </div>
      {showPayload ? (
        <pre
          aria-label="Task payload"
          className="bg-slate-10 mt-1 max-h-96 overflow-auto rounded p-2 text-xs"
        >
          {JSON.stringify(task, null, 2)}
        </pre>
      ) : null}
      <div className="text-slate-80 text-sm">{contextLine(task.context)}</div>
      <div className="text-slate-80 text-sm">
        {hint} {task.completion_event_type ? <EventTag type={task.completion_event_type} /> : null}
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        {isUpload ? (
          <>
            <input
              aria-label="File name"
              placeholder="file name, e.g. w9.pdf"
              value={fileName}
              onChange={(event) => setFileName(event.target.value)}
              className={inputClass + " w-44"}
            />
            <ConsoleButton primary disabled={busy} onClick={() => void doUpload()}>
              Upload
            </ConsoleButton>
            {completionEvent}
          </>
        ) : options.length > 0 ? (
          <>
            <span className="flex flex-wrap gap-1" role="group" aria-label="Answers">
              {options.map((o) => (
                <button
                  key={o.status}
                  type="button"
                  aria-pressed={chosen === o.status}
                  onClick={() => {
                    setChosen(o.status);
                    // a lookup answered by a person: start from data that matches the customer
                    const sample =
                      o.ask_data && !dataText.trim() ? lookupAnswerSample(task.context) : null;
                    if (sample) setDataText(JSON.stringify(sample, null, 2));
                    // the HIN HIBCC holds: a number made from the customer code
                    if (o.ask_identifiers.includes("hin") && !ids.hin?.trim() && tenantCode) {
                      setIds((s) => ({ ...s, hin: hinSample(tenantCode) }));
                    }
                  }}
                  className={
                    "rounded-full border px-3 py-0.5 text-sm " +
                    (chosen === o.status
                      ? "border-sky-700 bg-sky-100 text-sky-900"
                      : "border-slate-40 text-slate bg-white")
                  }
                >
                  {o.label}
                </button>
              ))}
            </span>
            {option ? (
              <>
                <Boxes
                  names={option.ask_identifiers}
                  placeholder={(t) => `${t.toUpperCase()} number`}
                  values={ids}
                  onChange={(k, v) => setIds((s) => ({ ...s, [k]: v }))}
                />
                <Boxes
                  names={option.ask_values}
                  placeholder={label}
                  values={vals}
                  onChange={(k, v) => setVals((s) => ({ ...s, [k]: v }))}
                />
                {option.ask_data ? (
                  <textarea
                    aria-label="Data received (JSON)"
                    placeholder='Data received from the system, as JSON (optional), e.g. {"name": "..."}'
                    value={dataText}
                    onChange={(event) => setDataText(event.target.value)}
                    rows={6}
                    className={inputClass + " w-full font-mono text-xs"}
                  />
                ) : null}
                {option.ask_owner ? (
                  <select
                    aria-label="Owner"
                    value={owner}
                    onChange={(event) => setOwner(event.target.value)}
                    className={inputClass + " min-w-64"}
                  >
                    <option value="">
                      {staff.isPending
                        ? "Loading the users..."
                        : staff.isError
                          ? `Could not load: ${errorText(staff.error)}`
                          : staff.data?.length
                            ? `Pick the ${option.owner_role ?? "owner"}...`
                            : `No user holds ${option.owner_role ?? "that role"}`}
                    </option>
                    {(staff.data ?? []).map((s) => (
                      <option key={s.user_id} value={s.user_id}>
                        {s.display_name}
                      </option>
                    ))}
                  </select>
                ) : null}
                {option.requires_note ? (
                  <input
                    aria-label="Reason"
                    placeholder={`Reason for "${option.label}" (required)`}
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    className={inputClass + " w-72"}
                  />
                ) : null}
              </>
            ) : null}
            <ConsoleButton
              primary
              disabled={busy}
              onClick={() => (option ? void submit(option) : setMessage("Choose an answer first."))}
            >
              Answer
            </ConsoleButton>
            {completionEvent}
          </>
        ) : (
          <>
            <Boxes
              names={task.asks_identifiers}
              placeholder={(t) => `${t.toUpperCase()} number`}
              values={ids}
              onChange={(k, v) => setIds((s) => ({ ...s, [k]: v }))}
            />
            <Boxes
              names={task.asks_values}
              placeholder={label}
              values={vals}
              onChange={(k, v) => setVals((s) => ({ ...s, [k]: v }))}
            />
            <ConsoleButton primary disabled={busy} onClick={() => void submit(undefined)}>
              Approve
            </ConsoleButton>
            {completionEvent}
          </>
        )}
      </div>
      {message ? (
        <div role="status" className="bg-slate-10 mt-1 rounded p-1 font-mono text-xs">
          {message}
        </div>
      ) : null}
    </div>
  );
}
