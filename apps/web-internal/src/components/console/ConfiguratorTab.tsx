import type { CfgWorkflow } from "@mckesson/api-types";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  isNotEnabled,
  isRefused,
  useCfgKey,
  useCfgVersion,
  useCfgWorkflows,
  useMakeDraft,
  useMoveVersion,
  useValidateVersion,
} from "../../lib/wfConsoleApi";
import { FactsView, MilestonesView, StepsView } from "./ConfiguratorEditors";
import { ConfirmDialog } from "./ConfirmDialog";
import { failureText, NoteText, useNote } from "./ConfiguratorParts";
import { Card, ConsoleButton, Muted, Problem, inputClass } from "./consoleParts";

type View = "steps" | "facts" | "milestones";

const versionLabel = (w: CfgWorkflow, v: CfgWorkflow["versions"][number]): string =>
  `${w.workflow_key} v${v.version_no} (${v.status}${v.is_current ? ", current" : ""})`;

/** Why the list could not be read: the configurator is a separate permission of the engine. */
function ListProblem({ error }: { error: unknown }) {
  if (isRefused(error)) {
    return (
      <Problem>
        Your account may not use the Configurator Engine: the workflow runner needs the{" "}
        <code>configurator.access</code> permission for it. The other tabs are not affected.
      </Problem>
    );
  }
  if (isNotEnabled(error)) {
    return <Problem>The Configurator Engine is not enabled in this environment.</Problem>;
  }
  return <Problem>{failureText(error)}</Problem>;
}

/** Edit the workflow definition: a version is a draft, then validated, approved and published.
 *  A published version cannot be changed: "Create / open draft" copies the newest version. */
export function ConfiguratorTab() {
  const queryClient = useQueryClient();
  const cfgKey = useCfgKey();
  const workflows = useCfgWorkflows();
  const [versionId, setVersionId] = useState("");
  const [view, setView] = useState<View>("steps");
  const version = useCfgVersion(versionId || null);
  const draft = useMakeDraft();
  const validate = useValidateVersion();
  const approve = useMoveVersion("approve");
  const publish = useMoveVersion("publish");
  const { note, setNote } = useNote();
  const [confirmingPublish, setConfirmingPublish] = useState(false);

  const all = workflows.data ?? [];
  const choices = all.flatMap((w) => w.versions.map((v) => ({ id: v.version_id, w, v })));

  // Nothing chosen, or the chosen one is gone: the first version.
  const data = workflows.data;
  useEffect(() => {
    if (!data) return;
    const ids = data.flatMap((w) => w.versions.map((v) => v.version_id));
    if (!ids.includes(versionId)) setVersionId(ids[0] ?? "");
  }, [data, versionId]);

  if (workflows.isPending) return <Muted>Loading...</Muted>;
  if (workflows.isError) {
    return (
      <Card title="Configurator Engine">
        <ListProblem error={workflows.error} />
      </Card>
    );
  }

  const current = version.data;
  const status = current?.status ?? "";
  const say = (text: string, bad = false) => setNote({ text, bad });
  const fail = (error: unknown) => say(failureText(error), true);

  const makeDraft = () => {
    const owner = choices.find((c) => c.id === versionId)?.w ?? all[0];
    if (!owner) return;
    draft.mutate(owner.workflow_key, {
      onSuccess: (r) => {
        say(
          r.created
            ? `Draft v${r.version_no} created from the newest version.`
            : `Draft v${r.version_no} is already open.`,
        );
        setVersionId(r.version_id);
      },
      onError: fail,
    });
  };

  const check = () =>
    current &&
    validate.mutate(current.version_id, {
      onSuccess: (r) =>
        say(
          r.valid
            ? "Valid: the controller can read this version."
            : r.problems.slice(0, 5).join(" | "),
          !r.valid,
        ),
      onError: fail,
    });

  const approveIt = () =>
    current &&
    approve.mutate(current.version_id, {
      onSuccess: () => say("Approved (by the dev approver)."),
      onError: fail,
    });

  const publishIt = () => {
    if (!current) return;
    setConfirmingPublish(true);
  };
  const confirmPublish = () => {
    setConfirmingPublish(false);
    if (!current) return;
    publish.mutate(current.version_id, {
      onSuccess: () => say("Published and current."),
      onError: fail,
    });
  };

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <label className="font-semibold">
          Workflow version{" "}
          <select
            value={versionId}
            onChange={(e) => setVersionId(e.target.value)}
            className={inputClass + " min-w-72 font-normal"}
          >
            {choices.length === 0 ? <option value="">(no workflows)</option> : null}
            {choices.map((c) => (
              <option key={c.id} value={c.id}>
                {versionLabel(c.w, c.v)}
              </option>
            ))}
          </select>
        </label>
        <ConsoleButton onClick={() => void queryClient.invalidateQueries({ queryKey: cfgKey })}>
          Refresh
        </ConsoleButton>
        <ConsoleButton onClick={makeDraft} disabled={choices.length === 0 || draft.isPending}>
          Create / open draft
        </ConsoleButton>
        <ConsoleButton onClick={check} disabled={!current || validate.isPending}>
          Validate
        </ConsoleButton>
        <ConsoleButton
          primary
          onClick={approveIt}
          disabled={status !== "draft" || approve.isPending}
        >
          Approve
        </ConsoleButton>
        <ConsoleButton
          primary
          onClick={publishIt}
          disabled={status !== "approved" || publish.isPending}
        >
          Publish
        </ConsoleButton>
        <NoteText note={note} />
      </div>
      {version.isError ? <Problem>{failureText(version.error)}</Problem> : null}
      {current ? (
        <>
          <Card>
            <b>
              {current.workflow_key} version {current.version_no}
            </b>{" "}
            is <b>{current.status}</b>
            {current.editable ? (
              " - you can edit it."
            ) : (
              <Muted>Read only. Use "Create / open draft" to change the workflow.</Muted>
            )}
          </Card>
          <div className="mb-3 flex gap-2" role="group" aria-label="Definition views">
            {(
              [
                ["steps", `Steps (${current.steps.length})`],
                ["facts", `Facts (${current.facts.length})`],
                ["milestones", `Handoff milestones (${current.milestones.length})`],
              ] as const
            ).map(([key, text]) => (
              <ConsoleButton key={key} primary={view === key} onClick={() => setView(key)}>
                {text}
              </ConsoleButton>
            ))}
          </div>
          {view === "steps" ? <StepsView version={current} /> : null}
          {view === "facts" ? <FactsView version={current} /> : null}
          {view === "milestones" ? <MilestonesView version={current} /> : null}
        </>
      ) : version.isPending && versionId ? (
        <Muted>Loading...</Muted>
      ) : null}
      {confirmingPublish ? (
        <ConfirmDialog
          title="Publish this version?"
          message="New onboardings will start on it. A published version cannot be changed."
          confirmLabel="Publish version"
          onCancel={() => setConfirmingPublish(false)}
          onConfirm={confirmPublish}
        />
      ) : null}
    </div>
  );
}
