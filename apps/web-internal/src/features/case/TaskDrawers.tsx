import type {
  AnswerTaskRequest,
  CaseTask,
  CaseTaskAnswer,
  QueueStaffMember,
} from "@mckesson/api-types";
import { FieldError, Alert, Button, Drawer, RadioList, TextArea, TextField } from "@mckesson/ui";
import { useState, type ReactNode } from "react";
import { CASE, TASK_DRAWER, TASKS } from "../../content/caseCopy";

// The task drawers of Case Details (every side task opens in the right drawer). A workflow task is
// answered as the engine takes it (`POST /tasks/{id}/approve`): one of its answers, with the note,
// the values or the owner that answer asks for. A later step's task is handed off or reassigned
// as in the prototype.

/** At this many open cases the drawer warns that the person's queue is heavy (prototype). */
export const HEAVY_QUEUE = 8;
// The API's limits (`AnswerTaskRequest`, `ReassignTaskRequest`).
const NOTE_MAX = 1000;
const VALUE_MAX = 500;

function People({
  legend,
  name,
  people,
  value,
  onChange,
  error,
}: {
  legend: string;
  name: string;
  people: QueueStaffMember[];
  value: string;
  onChange: (id: string) => void;
  error?: string;
}) {
  const chosen = people.find((p) => p.id === value);
  const load = chosen?.openCases ?? 0;
  return (
    <div className="flex flex-col gap-3">
      <RadioList
        legend={legend}
        name={name}
        value={value}
        divider={false}
        options={people.map((p) => ({
          value: p.id,
          label: (
            <span>
              {p.name}
              {p.openCases != null && (
                <span className="text-(--cc-muted-fg)">
                  {" "}
                  · {TASK_DRAWER.ownerCount(p.openCases)}
                </span>
              )}
            </span>
          ),
        }))}
        onChange={onChange}
      />
      <FieldError>{error ? error : undefined}</FieldError>
      {chosen && load >= HEAVY_QUEUE && (
        <Alert type="warning" title={TASK_DRAWER.heavy(chosen.name, load)}>
          {TASK_DRAWER.heavyBody}
        </Alert>
      )}
    </div>
  );
}

export function Footer({
  busy,
  save,
  onSave,
  onClose,
}: {
  busy: boolean;
  /** The save button's label. */
  save: string;
  onSave: () => void;
  onClose: () => void;
}) {
  return (
    <>
      <Button className="flex-1" disabled={busy} onClick={onSave}>
        {busy ? TASK_DRAWER.working : save}
      </Button>
      <Button variant="secondary" className="flex-1" disabled={busy} onClick={onClose}>
        {TASK_DRAWER.cancel}
      </Button>
    </>
  );
}

/** Why a save failed, with the reference to quote to support when the server gave one. */
export interface SaveFailure {
  message: string;
  reference?: string | null;
}

export function SaveError({ error }: { error?: SaveFailure | null }) {
  if (!error) return null;
  return (
    <Alert type="error" title={error.reference ? error.message : undefined}>
      {error.reference ? CASE.reference(error.reference) : error.message}
    </Alert>
  );
}

export function Body({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-6">{children}</div>;
}

interface AnswerForm {
  answer: string;
  note: string;
  values: Record<string, string>;
  ownerId: string;
}

const EMPTY: AnswerForm = { answer: "", note: "", values: {}, ownerId: "" };

/** Respond to a workflow task (or complete a later step's task that asks for more). */
export function AnswerTaskDrawer({
  task,
  context,
  assignees,
  busy,
  error,
  onSubmit,
  onClose,
}: {
  task: CaseTask | null;
  /** The line under the title: the practice and the case number. */
  context: string;
  assignees: QueueStaffMember[];
  busy: boolean;
  /** Why the last save failed, when the drawer stayed open for another try. */
  error?: SaveFailure | null;
  onSubmit: (task: CaseTask, body: AnswerTaskRequest) => void;
  onClose: () => void;
}) {
  const [form, setForm] = useState<AnswerForm>(EMPTY);
  const [tried, setTried] = useState(false);
  // Another task, or the drawer closed: start again from nothing (reset while rendering, so the
  // new task never shows the last one's answers for a frame).
  const taskId = task?.id ?? null;
  const [shownFor, setShownFor] = useState(taskId);
  if (shownFor !== taskId) {
    setShownFor(taskId);
    setForm(EMPTY);
    setTried(false);
  }

  const answers = task?.answers ?? [];
  const only = answers.length === 1 ? answers[0] : undefined;
  const chosen: CaseTaskAnswer | undefined = only ?? answers.find((a) => a.status === form.answer);
  const missing = {
    answer: !chosen,
    note: !!chosen?.requiresNote && !form.note.trim(),
    owner: !!chosen?.askOwner && !form.ownerId,
    values: (chosen?.askValues ?? []).filter((v) => !(form.values[v] ?? "").trim()),
  };
  const valid = !missing.answer && !missing.note && !missing.owner && !missing.values.length;
  const req = (bad: boolean) => (tried && bad ? TASK_DRAWER.required : undefined);

  const submit = () => {
    setTried(true);
    if (!task || !chosen || !valid) return;
    const body: AnswerTaskRequest = { answer: chosen.status };
    if (form.note.trim()) body.note = form.note.trim();
    if (chosen.askValues.length)
      body.values = Object.fromEntries(chosen.askValues.map((v) => [v, form.values[v]!.trim()]));
    if (chosen.askOwner) body.ownerId = form.ownerId;
    onSubmit(task, body);
  };

  return (
    <Drawer
      size="wide"
      open={task !== null}
      onClose={onClose}
      title={TASK_DRAWER.answerTitle}
      description={context}
      footer={
        task && <Footer busy={busy} save={TASK_DRAWER.submit} onSave={submit} onClose={onClose} />
      }
    >
      {task && (
        <Body>
          <SaveError error={error} />
          <p className="text-(--panel-title-fg) type-body-l m-0 font-semibold">{task.title}</p>
          {task.openQuestion && (
            <Alert type="warning" title={TASKS.openQuestion}>
              {task.openQuestion}
            </Alert>
          )}
          {answers.length > 1 && (
            <div className="flex flex-col gap-2">
              <RadioList
                legend={TASK_DRAWER.chooseAnswer}
                name={`answer-${task.id}`}
                value={form.answer}
                divider={false}
                options={answers.map((a) => ({ value: a.status, label: a.label }))}
                onChange={(answer) => setForm((f) => ({ ...f, answer }))}
              />
              <FieldError>{req(missing.answer) ? TASK_DRAWER.required : undefined}</FieldError>
            </div>
          )}
          {only && <p className="type-body-m text-(--panel-title-fg) m-0">{only.label}</p>}
          {chosen?.endsCase && (
            <Alert type="warning" title={TASK_DRAWER.endsCaseTitle}>
              {TASK_DRAWER.endsCaseBody}
            </Alert>
          )}
          {chosen?.askValues.map((v) => (
            <TextField
              key={v}
              id={`value-${v}`}
              label={TASK_DRAWER.values[v] ?? v}
              value={form.values[v] ?? ""}
              maxLength={VALUE_MAX}
              errorText={req(missing.values.includes(v))}
              onChange={(e) =>
                setForm((f) => ({ ...f, values: { ...f.values, [v]: e.target.value } }))
              }
            />
          ))}
          {chosen?.askOwner && (
            <People
              legend={TASK_DRAWER.ownerLegend}
              name={`owner-${task.id}`}
              people={assignees}
              value={form.ownerId}
              onChange={(ownerId) => setForm((f) => ({ ...f, ownerId }))}
              error={tried && missing.owner ? TASK_DRAWER.chooseOwner : undefined}
            />
          )}
          {chosen && (
            <TextArea
              id={`note-${task.id}`}
              label={chosen.requiresNote ? TASK_DRAWER.noteLabel : TASK_DRAWER.noteOptional}
              helperText={chosen.requiresNote ? TASK_DRAWER.noteHelp : undefined}
              errorText={req(missing.note)}
              value={form.note}
              maxLength={NOTE_MAX}
              onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))}
            />
          )}
        </Body>
      )}
    </Drawer>
  );
}
