import { WORK_FUNCTION_LABELS, type CaseDetailResponse, type CaseTask } from "@mckesson/api-types";
import {
  Alert,
  Button,
  CellText,
  DataTable,
  EmptyState,
  Panel,
  Pill,
  Skeleton,
  Toggletip,
  type DataTableColumn,
  type PillTone,
} from "@mckesson/ui";
import { useState } from "react";
import { CASE, TASK_DRAWER, TASKS } from "../../content/caseCopy";
import { useAnswerTask, useCaseTasks } from "../../lib/caseApi";
import type { QueueApiError } from "../../lib/queueApi";
import { isoDate } from "../queue/format";
import { AnswerTaskDrawer, type SaveFailure } from "./TaskDrawers";
import { PageFeedback } from "./PageFeedback";

// Case Details "Tasks" (prototype `tasksTab`): the case's open tasks and its completed ones, as
// the role sees them (the server decides which, and what the viewer may do with each).
// They are the workflow's tasks of steps 1 and 2: "Respond" opens the drawer with the engine's
// answers. A task waits in its team's queue; the engine assigns no one.

function statusPill(t: CaseTask): { tone: PillTone; label: string } {
  switch (t.status) {
    case "in_progress":
      return { tone: "blue", label: TASKS.status.in_progress };
    case "done":
      return { tone: "teal", label: TASKS.status.done };
    case "cancelled":
      return { tone: "gray", label: TASKS.status.cancelled };
    default:
      return { tone: "gray", label: TASKS.status.open };
  }
}

function TaskCell({ t }: { t: CaseTask }) {
  const where = [t.step, t.team].filter(Boolean).join(" · ");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <span className="text-(--panel-title-fg) type-body-m font-semibold">{t.title}</span>
      <span className="text-(--cc-muted-fg) type-body-s flex flex-wrap items-center gap-1.5">
        {where}
        {t.openQuestion && (
          <span className="inline-flex items-center gap-1">
            · {TASKS.openQuestion}
            <Toggletip text={t.openQuestion} label={TASKS.openQuestion} />
          </span>
        )}
      </span>
      {t.note && <span className="text-(--cc-muted-fg) type-body-s">{t.note}</span>}
    </div>
  );
}

function failure(error: QueueApiError | null): SaveFailure | null {
  if (!error) return null;
  const known =
    error.detail && Object.hasOwn(TASK_DRAWER.errors, error.detail)
      ? TASK_DRAWER.errors[error.detail]
      : undefined;
  return { message: known ?? TASK_DRAWER.fallbackError, reference: error.reference };
}

export function CaseTasks({ detail }: { detail: CaseDetailResponse }) {
  const caseId = detail.case.id;
  const query = useCaseTasks(caseId, detail.role);
  const action = useAnswerTask(caseId, detail.role);
  const [drawer, setDrawer] = useState<CaseTask | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const context = `${detail.case.practice} · ${detail.case.caseNumber}`;

  // One change at a time: while a save is running nothing else starts and the drawer stays open
  // (Cancel, Escape and the scrim wait), so the result always lands where the person is looking.
  const busy = action.isPending;
  const close = () => {
    if (busy) return;
    setDrawer(null);
    action.reset();
  };
  const open = (next: CaseTask) => {
    if (busy) return;
    setSaved(null);
    action.reset();
    setDrawer(next);
  };
  const done = (message: string) => {
    setSaved(message);
    setDrawer(null);
  };

  // Refused or gone on a refresh: the tasks loaded before are not this person's to see any more,
  // so they are taken down with their buttons (any other failure keeps them, with a warning).
  const lost = query.error?.status === 403 || query.error?.status === 404;
  if (!query.data || lost) {
    if (query.error) {
      return (
        <div className="flex flex-col items-start gap-4">
          <Alert type="error" title={TASKS.loadFailed}>
            {query.error.reference ? CASE.reference(query.error.reference) : CASE.loadFailedBody}
          </Alert>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            {TASKS.retry}
          </Button>
        </div>
      );
    }
    return (
      <div role="status" aria-label={TASKS.openTitle} className="flex flex-col gap-6">
        <Skeleton className="h-48" />
        <Skeleton className="h-32" />
      </div>
    );
  }

  const data = query.data;
  const team = data.function ? WORK_FUNCTION_LABELS[data.function] : null;
  const scope =
    team != null
      ? TASKS.scopeOwn(team)
      : detail.role === "bd.sales_ae"
        ? TASKS.scopeSales
        : TASKS.scopeAll;
  const openColumns: DataTableColumn<CaseTask>[] = [
    {
      key: "task",
      header: TASKS.colTask,
      width: "minmax(260px, 2.4fr)",
      cell: (t) => <TaskCell t={t} />,
    },
    {
      key: "assigned",
      header: TASKS.colAssigned,
      width: "minmax(150px, 1fr)",
      collapse: 2,
      cell: (t) => <CellText>{TASKS.queue(t.team)}</CellText>,
    },
    {
      key: "status",
      header: TASKS.colStatus,
      width: "130px",
      cell: (t) => {
        const p = statusPill(t);
        return <Pill tone={p.tone}>{p.label}</Pill>;
      },
    },
  ];
  const doneColumns: DataTableColumn<CaseTask>[] = [
    {
      key: "task",
      header: TASKS.colTask,
      width: "minmax(260px, 2.4fr)",
      cell: (t) => <TaskCell t={t} />,
    },
    {
      key: "outcome",
      header: TASKS.colStatus,
      width: "minmax(180px, 1.4fr)",
      collapse: 1,
      cell: (t) => (
        <CellText>{TASKS.doneBy(t.outcome ?? TASKS.status.done, t.completedBy)}</CellText>
      ),
    },
    {
      key: "completed",
      header: TASKS.colDone,
      width: "120px",
      cell: (t) => <CellText>{t.completedAt ? isoDate(t.completedAt) : TASKS.noDue}</CellText>,
    },
  ];

  const actions = (t: CaseTask) =>
    t.canAnswer ? (
      <div className="flex items-center justify-end gap-2">
        <Button
          compact
          disabled={busy}
          onClick={() => open(t)}
          aria-label={`${TASKS.answer}: ${t.title}`}
        >
          {TASKS.answer}
        </Button>
      </div>
    ) : null;
  const anyActions = data.open.some((t) => t.canAnswer);

  return (
    <div className="flex flex-col gap-6">
      <PageFeedback error={query.error} saved={saved} />
      <Panel title={TASKS.openTitle} count={data.open.length} description={scope}>
        {data.open.length ? (
          <DataTable
            label={TASKS.openTitle}
            columns={openColumns}
            rows={data.open}
            rowKey={(t) => t.id}
            rowAction={anyActions ? actions : undefined}
            rowActionWidth={anyActions ? "140px" : undefined}
          />
        ) : (
          <EmptyState title={team ? TASKS.noOpenFor(team) : TASKS.noOpen}>
            {TASKS.noOpenBody}
          </EmptyState>
        )}
      </Panel>
      <Panel title={TASKS.completedTitle} count={data.completed.length}>
        {data.completed.length ? (
          <DataTable
            label={TASKS.completedTitle}
            columns={doneColumns}
            rows={data.completed}
            rowKey={(t) => t.id}
          />
        ) : (
          <p className="type-body-m text-(--cc-muted-fg) m-0">{TASKS.noCompleted}</p>
        )}
      </Panel>

      <AnswerTaskDrawer
        task={drawer}
        context={context}
        assignees={data.assignees}
        busy={busy}
        error={failure(action.error)}
        onClose={close}
        onSubmit={(task, body) =>
          action.mutate(
            { taskId: task.id, body },
            { onSuccess: () => done(TASK_DRAWER.saved.answered(task.title)) },
          )
        }
      />
    </div>
  );
}
