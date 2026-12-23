import type {
  CfgAction,
  CfgDependency,
  CfgFact,
  CfgMilestone,
  CfgStep,
  CfgVersion,
} from "@mckesson/api-types";
import { useState } from "react";
import { useAddMilestone, useCfgPatch, useDeleteMilestone } from "../../lib/wfConsoleApi";
import { Field, JsonBox, NoteText, jsonText, parseJson, useNote } from "./ConfiguratorParts";
import { ConfirmDialog } from "./ConfirmDialog";
import { Card, ConsoleButton, DataTable, Muted, Tag, inputClass } from "./consoleParts";

// The three views of the Configurator Engine tab: steps (with their dependencies and actions),
// facts and the handoff milestones. Each saves the fields the engine lets a draft change, and
// nothing else (a published version is read only: every control is disabled).

const GRID = "grid items-start gap-4 lg:grid-cols-[minmax(16rem,1fr)_2fr]";

function PickLink({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={"text-sky-800 underline " + (active ? "font-bold" : "")}
    >
      {children}
    </button>
  );
}

// ----------------------------------------------------------------------------------------- steps

function StepForm({ step, readOnly }: { step: CfgStep; readOnly: boolean }) {
  const patch = useCfgPatch("step");
  const { note, setNote, run } = useNote();
  const [name, setName] = useState(step.name);
  const [who, setWho] = useState(step.who.join(", "));
  const [position, setPosition] = useState(String(step.position));
  const [enabled, setEnabled] = useState(step.enabled);
  const [doneWhen, setDoneWhen] = useState(jsonText(step.done_when));
  const [documents, setDocuments] = useState(jsonText(step.documents ?? []));
  const [description, setDescription] = useState(step.description ?? "");

  const save = () => {
    const done = parseJson(doneWhen);
    const docs = parseJson(documents);
    if (!done || !docs) {
      setNote({ text: "Done when or Documents is not valid JSON.", bad: true });
      return;
    }
    void run(() =>
      patch.mutateAsync({
        id: step.id,
        body: {
          name: name.trim(),
          who: who
            .split(",")
            .map((x) => x.trim())
            .filter(Boolean),
          position: Number(position),
          enabled,
          done_when: done.value,
          documents: docs.value,
          description,
        },
      }),
    );
  };

  return (
    <Card title={`${step.code} ${step.name}  (${step.scope})`}>
      <Field label="Name">
        <input
          value={name}
          disabled={readOnly}
          onChange={(e) => setName(e.target.value)}
          className={inputClass + " w-full"}
        />
      </Field>
      <Field label="Who does the work (comma separated)">
        <input
          value={who}
          disabled={readOnly}
          onChange={(e) => setWho(e.target.value)}
          className={inputClass + " w-full"}
        />
      </Field>
      <Field label="Position">
        <input
          type="number"
          value={position}
          disabled={readOnly}
          onChange={(e) => setPosition(e.target.value)}
          className={inputClass + " w-24"}
        />
      </Field>
      <label className="my-2 block text-sm">
        <input
          type="checkbox"
          checked={enabled}
          disabled={readOnly}
          onChange={(e) => setEnabled(e.target.checked)}
        />{" "}
        Enabled
      </label>
      <JsonBox
        label="Done when (condition)"
        value={doneWhen}
        onChange={setDoneWhen}
        readOnly={readOnly}
      />
      <JsonBox
        label={
          'Documents it needs before it is done: [{"type": "w_9"} or {"from_rule": "required_documents"}]'
        }
        value={documents}
        onChange={setDocuments}
        readOnly={readOnly}
        rows={3}
      />
      <Field label="Description">
        <textarea
          value={description}
          readOnly={readOnly}
          rows={3}
          onChange={(e) => setDescription(e.target.value)}
          className={inputClass + " w-full"}
        />
      </Field>
      <ConsoleButton primary disabled={readOnly || patch.isPending} onClick={save}>
        Save step
      </ConsoleButton>{" "}
      <NoteText note={note} />
    </Card>
  );
}

function DependencyForm({
  dependency,
  readOnly,
}: {
  dependency: CfgDependency;
  readOnly: boolean;
}) {
  const patch = useCfgPatch("dependency");
  const { note, setNote, run } = useNote();
  const [label, setLabel] = useState(dependency.label);
  const [material, setMaterial] = useState(dependency.is_material);
  const [condition, setCondition] = useState(jsonText(dependency.condition));

  const save = () => {
    const parsed = parseJson(condition);
    if (!parsed) {
      setNote({ text: "Not valid JSON.", bad: true });
      return;
    }
    void run(() =>
      patch.mutateAsync({
        id: dependency.id,
        body: { label: label.trim(), is_material: material, condition: parsed.value },
      }),
    );
  };

  return (
    <div className="border-slate-20 border-t py-2">
      <Field label="Label">
        <input
          value={label}
          disabled={readOnly}
          onChange={(e) => setLabel(e.target.value)}
          className={inputClass + " w-full"}
        />
      </Field>
      <label className="block text-sm">
        <input
          type="checkbox"
          checked={material}
          disabled={readOnly}
          onChange={(e) => setMaterial(e.target.checked)}
        />{" "}
        Material (a change makes the started step stale)
      </label>
      <JsonBox
        label="Condition"
        value={condition}
        onChange={setCondition}
        readOnly={readOnly}
        rows={4}
      />
      <ConsoleButton disabled={readOnly || patch.isPending} onClick={save}>
        Save dependency
      </ConsoleButton>{" "}
      <NoteText note={note} />
    </div>
  );
}

const targetOf = (a: CfgAction): string =>
  typeof a.params.role === "string"
    ? `for ${a.params.role} (${String(a.params.user_type ?? "")})`
    : a.adapter_operation
      ? `adapter ${a.adapter_operation}`
      : a.template
        ? `template ${a.template} to ${a.audience ?? ""}`
        : "no target";

function ActionForm({ action, readOnly }: { action: CfgAction; readOnly: boolean }) {
  const patch = useCfgPatch("action");
  const { note, setNote, run } = useNote();
  const [fires, setFires] = useState(action.fires_when);
  const [position, setPosition] = useState(String(action.position));
  const [params, setParams] = useState(jsonText(action.params));

  const save = () => {
    const parsed = parseJson(params);
    if (!parsed) {
      setNote({ text: "Not valid JSON.", bad: true });
      return;
    }
    void run(() =>
      patch.mutateAsync({
        id: action.id,
        body: { fires_when: fires, position: Number(position), params: parsed.value },
      }),
    );
  };

  return (
    <div className="border-slate-20 border-t py-2">
      <b>{action.action_type}</b> <Tag>{targetOf(action)}</Tag>
      <div className="flex flex-wrap gap-4">
        <Field label="Fires when">
          <select
            value={fires}
            disabled={readOnly}
            onChange={(e) => setFires(e.target.value)}
            className={inputClass}
          >
            {["on_start", "on_done"].map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Position">
          <input
            type="number"
            value={position}
            disabled={readOnly}
            onChange={(e) => setPosition(e.target.value)}
            className={inputClass + " w-24"}
          />
        </Field>
      </div>
      <JsonBox
        label="Parameters"
        value={params}
        onChange={setParams}
        readOnly={readOnly}
        rows={6}
      />
      <ConsoleButton disabled={readOnly || patch.isPending} onClick={save}>
        Save action
      </ConsoleButton>{" "}
      <NoteText note={note} />
    </div>
  );
}

export function StepsView({ version }: { version: CfgVersion }) {
  const [stepId, setStepId] = useState("");
  const readOnly = !version.editable;
  const step = version.steps.find((s) => s.id === stepId);
  return (
    <div className={GRID}>
      <div className="max-h-[70vh] overflow-auto">
        <DataTable
          head={["Code", "Step", "Scope"]}
          rows={version.steps.map((s) => ({
            key: s.id,
            cells: [
              <PickLink key="c" active={s.id === stepId} onClick={() => setStepId(s.id)}>
                {s.code}
              </PickLink>,
              s.name,
              s.scope,
            ],
          }))}
        />
      </div>
      <div>
        {!step ? (
          <Muted>Pick a step on the left.</Muted>
        ) : (
          // Keyed by the saved row: after a save the engine's answer replaces what was typed.
          <div key={`${step.id}:${JSON.stringify(step)}`}>
            <StepForm step={step} readOnly={readOnly} />
            <Card title={`Dependencies (${step.dependencies.length})`}>
              {step.dependencies.map((d) => (
                <DependencyForm key={d.id} dependency={d} readOnly={readOnly} />
              ))}
            </Card>
            <Card title={`Actions (${step.actions.length})`}>
              {step.actions.map((a) => (
                <ActionForm key={a.id} action={a} readOnly={readOnly} />
              ))}
            </Card>
          </div>
        )}
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------------------- facts

function FactForm({ fact, readOnly }: { fact: CfgFact; readOnly: boolean }) {
  const patch = useCfgPatch("fact");
  const { note, setNote, run } = useNote();
  const [label, setLabel] = useState(fact.label);
  const [expression, setExpression] = useState(jsonText(fact.expression));
  const [description, setDescription] = useState(fact.description ?? "");

  const save = () => {
    const parsed = parseJson(expression);
    if (!parsed) {
      setNote({ text: "Expression is not valid JSON.", bad: true });
      return;
    }
    void run(() =>
      patch.mutateAsync({
        id: fact.id,
        body: { label: label.trim(), expression: parsed.value, description },
      }),
    );
  };

  return (
    <Card title={`${fact.fact_key}  (${fact.scope})`}>
      {fact.rule ? (
        <Muted>
          Depends on the rule {fact.rule} (the rules engine is not integrated: it is always false).
        </Muted>
      ) : null}
      <Field label="Label">
        <input
          value={label}
          disabled={readOnly}
          onChange={(e) => setLabel(e.target.value)}
          className={inputClass + " w-full"}
        />
      </Field>
      <JsonBox
        label="Expression"
        value={expression}
        onChange={setExpression}
        readOnly={readOnly}
        rows={8}
      />
      <Field label="Description">
        <textarea
          value={description}
          readOnly={readOnly}
          rows={3}
          onChange={(e) => setDescription(e.target.value)}
          className={inputClass + " w-full"}
        />
      </Field>
      <ConsoleButton primary disabled={readOnly || patch.isPending} onClick={save}>
        Save fact
      </ConsoleButton>{" "}
      <NoteText note={note} />
    </Card>
  );
}

export function FactsView({ version }: { version: CfgVersion }) {
  const [factId, setFactId] = useState("");
  const [filter, setFilter] = useState("");
  const readOnly = !version.editable;
  const q = filter.toLowerCase();
  const fact = version.facts.find((f) => f.id === factId);
  return (
    <div className={GRID}>
      <div>
        <input
          aria-label="Filter facts"
          placeholder="filter facts..."
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className={inputClass + " mb-2 w-full"}
        />
        <div className="max-h-[70vh] overflow-auto">
          <DataTable
            head={["Fact", "Rule"]}
            rows={version.facts
              .filter((f) => !q || f.fact_key.includes(q) || f.label.toLowerCase().includes(q))
              .map((f) => ({
                key: f.id,
                cells: [
                  <PickLink key="k" active={f.id === factId} onClick={() => setFactId(f.id)}>
                    {f.fact_key}
                  </PickLink>,
                  f.rule ?? "",
                ],
              }))}
          />
        </div>
      </div>
      <div>
        {!fact ? (
          <Muted>Pick a fact on the left.</Muted>
        ) : (
          <FactForm key={`${fact.id}:${JSON.stringify(fact)}`} fact={fact} readOnly={readOnly} />
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------ milestones

function FactSelect({
  facts,
  value,
  onChange,
  readOnly,
  label,
}: {
  facts: string[];
  value: string;
  onChange: (next: string) => void;
  readOnly: boolean;
  label: string;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      disabled={readOnly}
      onChange={(e) => onChange(e.target.value)}
      className={inputClass + " w-full"}
    >
      {facts.map((k) => (
        <option key={k} value={k}>
          {k}
        </option>
      ))}
    </select>
  );
}

function MilestoneRow({
  milestone,
  facts,
  readOnly,
}: {
  milestone: CfgMilestone;
  facts: string[];
  readOnly: boolean;
}) {
  const patch = useCfgPatch("milestone");
  const remove = useDeleteMilestone();
  const { note, run } = useNote();
  const [label, setLabel] = useState(milestone.label);
  const [position, setPosition] = useState(String(milestone.position));
  const [fact, setFact] = useState(milestone.fact_key);
  const [confirming, setConfirming] = useState(false);
  return (
    <tr>
      <td className="border-slate-10 border-b px-2 py-1">
        <input
          aria-label="Order"
          type="number"
          min={1}
          value={position}
          disabled={readOnly}
          onChange={(e) => setPosition(e.target.value)}
          className={inputClass + " w-16"}
        />
      </td>
      <td className="border-slate-10 border-b px-2 py-1">
        <input
          aria-label="Milestone"
          value={label}
          disabled={readOnly}
          onChange={(e) => setLabel(e.target.value)}
          className={inputClass + " w-full"}
        />
      </td>
      <td className="border-slate-10 border-b px-2 py-1">
        <FactSelect
          label="Reached when this fact is true"
          facts={facts}
          value={fact}
          onChange={setFact}
          readOnly={readOnly}
        />
      </td>
      <td className="border-slate-10 border-b px-2 py-1">
        <ConsoleButton
          primary
          disabled={readOnly || patch.isPending}
          onClick={() =>
            void run(() =>
              patch.mutateAsync({
                id: milestone.id,
                body: { label: label.trim(), position: Number(position), fact_key: fact },
              }),
            )
          }
        >
          Save
        </ConsoleButton>{" "}
        <ConsoleButton disabled={readOnly || remove.isPending} onClick={() => setConfirming(true)}>
          Remove
        </ConsoleButton>{" "}
        <NoteText note={note} />
        {confirming ? (
          <ConfirmDialog
            title="Remove this milestone?"
            message={`Remove the milestone ${milestone.label}? Onboardings that reach it no longer report it.`}
            confirmLabel="Remove milestone"
            onCancel={() => setConfirming(false)}
            onConfirm={() => {
              setConfirming(false);
              void run(() => remove.mutateAsync(milestone.id));
            }}
          />
        ) : null}
      </td>
    </tr>
  );
}

function FunctionGroup({
  functionKey,
  functionLabel,
  items,
  facts,
  readOnly,
}: {
  functionKey: string;
  functionLabel: string;
  items: CfgMilestone[];
  facts: string[];
  readOnly: boolean;
}) {
  const patch = useCfgPatch("milestone");
  const { note, run } = useNote();
  const [name, setName] = useState(functionLabel);
  return (
    <div>
      <h3 className="mb-1 mt-4 font-semibold">{functionKey}</h3>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
        <label>
          Function name{" "}
          <input
            value={name}
            disabled={readOnly}
            onChange={(e) => setName(e.target.value)}
            className={inputClass + " w-64"}
          />
        </label>
        <ConsoleButton
          disabled={readOnly || patch.isPending}
          onClick={() =>
            void run(async () => {
              for (const m of items) {
                await patch.mutateAsync({ id: m.id, body: { function_label: name.trim() } });
              }
            })
          }
        >
          Rename
        </ConsoleButton>
        <NoteText note={note} />
      </div>
      <table className="w-full border-collapse text-left text-sm">
        <thead>
          <tr>
            {["Order", "Milestone", "Reached when this fact is true", ""].map((h) => (
              <th key={h} className="border-slate-20 border-b px-2 py-1 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            // Keyed by the saved row: after a save the engine's answer replaces what was typed.
            <MilestoneRow
              key={`${m.id}:${m.label}:${m.position}:${m.fact_key}`}
              milestone={m}
              facts={facts}
              readOnly={readOnly}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AddMilestone({ version, facts }: { version: CfgVersion; facts: string[] }) {
  const add = useAddMilestone();
  const { note, setNote, run } = useNote();
  const [fn, setFn] = useState("");
  const [fl, setFl] = useState("");
  const [position, setPosition] = useState("");
  const [key, setKey] = useState("");
  const [label, setLabel] = useState("");
  const [fact, setFact] = useState(facts[0] ?? "");
  const submit = () => {
    if (!fn.trim() || !key.trim() || !label.trim() || !position) {
      setNote({ text: "Function key, order, milestone key and label are needed.", bad: true });
      return;
    }
    void run(() =>
      add.mutateAsync({
        versionId: version.version_id,
        body: {
          function_key: fn.trim(),
          function_label: fl.trim() || fn.trim(),
          position: Number(position),
          milestone_key: key.trim(),
          label: label.trim(),
          fact_key: fact,
        },
      }),
    );
  };
  return (
    <div>
      <h3 className="mb-1 mt-4 font-semibold">Add a milestone</h3>
      <Muted>
        An existing function key adds to that function. A new key makes a new function (it goes
        last).
      </Muted>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input
          aria-label="Function key"
          placeholder="function key, e.g. credit"
          value={fn}
          onChange={(e) => setFn(e.target.value)}
          className={inputClass + " w-44"}
        />
        <input
          aria-label="Function name"
          placeholder="function name (new function)"
          value={fl}
          onChange={(e) => setFl(e.target.value)}
          className={inputClass + " w-52"}
        />
        <input
          aria-label="New order"
          type="number"
          min={1}
          placeholder="order"
          value={position}
          onChange={(e) => setPosition(e.target.value)}
          className={inputClass + " w-20"}
        />
        <input
          aria-label="Milestone key"
          placeholder="milestone key"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          className={inputClass + " w-44"}
        />
        <input
          aria-label="Milestone label"
          placeholder="label"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          className={inputClass + " w-56"}
        />
        <div className="w-56">
          <FactSelect
            label="New milestone fact"
            facts={facts}
            value={fact}
            onChange={setFact}
            readOnly={false}
          />
        </div>
        <ConsoleButton primary disabled={add.isPending} onClick={submit}>
          Add
        </ConsoleButton>
        <NoteText note={note} />
      </div>
    </div>
  );
}

export function MilestonesView({ version }: { version: CfgVersion }) {
  const readOnly = !version.editable;
  const facts = version.facts.map((f) => f.fact_key);
  const groups: { key: string; label: string; items: CfgMilestone[] }[] = [];
  for (const m of version.milestones) {
    let group = groups.find((g) => g.key === m.function_key);
    if (!group) {
      group = { key: m.function_key, label: m.function_label, items: [] };
      groups.push(group);
    }
    group.items.push(m);
  }
  return (
    <Card title="Handoff milestones">
      <Muted>
        The milestones each function needs, in order. A milestone is reached when its fact is true:
        pick the fact that says so (edit the fact in the Facts view). Changes apply to a draft;
        publish to make them live.
      </Muted>
      {groups.map((g) => (
        <FunctionGroup
          key={`${g.key}:${g.label}`}
          functionKey={g.key}
          functionLabel={g.label}
          items={g.items}
          facts={facts}
          readOnly={readOnly}
        />
      ))}
      {readOnly ? null : <AddMilestone version={version} facts={facts} />}
    </Card>
  );
}
