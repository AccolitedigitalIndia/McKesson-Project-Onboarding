// What Dr. Patel sees for a category he handed to a team member: who owns each part, how far along
import { greetName } from "./owners";
// it is, and every answer, all open so he can scan it. Edit on a part lets him change it himself.

import { useState } from "react";
import { Button } from "@onboard/ui";
import type { Ask, Contact } from "../types";
import { effectiveDoc } from "../derive";
import { usePlayground } from "../state";
import type { WizardPage } from "../data/journey";
import { Panel } from "../ui/common";
import { asksFor, docsFor, StepCards } from "./StepCards";
import { AnswerGrid } from "./AnswerGrid";
import { otherMissing } from "./Quiz";

export function AssignedSection({ page, owner }: { page: WizardPage; owner?: Contact }) {
  const { s, setAnswer, override } = usePlayground();
  const [editing, setEditing] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  const asks = page.kind === "asks" ? asksFor(page.stepIds, s.answers, page.id) : [];
  const docs = page.kind === "docs" ? docsFor(page.stepIds, s.answers, page.id) : [];
  const rows = [
    ...asks.map((a) => ({
      key: a.id,
      label: a.label,
      value: s.answers[a.id]?.value.trim() ?? "",
      ask: a as Ask | undefined,
    })),
    ...docs.map((d) => {
      const doc = effectiveDoc(s, d.id);
      return {
        key: d.id,
        label: d.title,
        value: doc.status === "pending" ? (doc.fileName ?? "") : "",
        ask: undefined as Ask | undefined,
        preview:
          doc.status === "pending" && doc.fileName
            ? { title: d.title, fileName: doc.fileName }
            : undefined,
      };
    }),
  ];

  function cancel() {
    setEditing(false);
    setDrafts({});
    setErrors({});
  }

  /** Apply the owner's edits over the teammate's answers. */
  function submit() {
    const bad: Record<string, string> = {};
    for (const a of asks) {
      const v = drafts[a.id];
      if (v === undefined) continue;
      if (otherMissing(a, v)) bad[a.id] = "Tell us what it is.";
      else if (v.trim() && a.validate?.(v)) bad[a.id] = a.validate(v) ?? "";
    }
    if (Object.keys(bad).length) {
      setErrors(bad);
      return;
    }
    for (const a of asks) {
      const v = drafts[a.id];
      if (v !== undefined && v !== (s.answers[a.id]?.value ?? ""))
        setAnswer(a.id, { value: v, state: "changed" });
    }
    if (owner) override(page.id, page.title, greetName(owner.name));
    cancel();
  }

  return (
    <Panel className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 className="type-h5 text-content-brand">
            {owner ? `${greetName(owner.name)} is handling this part` : "Review your answers"}
          </h2>
          <p className="type-body-m text-mck-navy-80">
            {owner
              ? "Look over their answers. You can edit anything yourself."
              : "Everything here is answered. Edit anything that needs a change."}
          </p>
        </div>
        {editing ? (
          <div className="flex flex-wrap gap-2">
            <Button onClick={submit}>Save</Button>
            <Button variant="secondary" onClick={cancel}>
              Cancel
            </Button>
          </div>
        ) : (
          <Button
            variant="secondary"
            onClick={() => {
              setDrafts({});
              setErrors({});
              setEditing(true);
            }}
          >
            Edit<span className="sr-only"> {page.title}</span>
          </Button>
        )}
      </div>
      <div className="border-border-default border-t pt-4">
        <AnswerGrid
          rows={editing ? rows.filter((r) => !docs.some((d) => d.id === r.key)) : rows}
          editing={editing}
          drafts={drafts}
          errors={errors}
          onDraft={(k, v) => {
            setDrafts({ ...drafts, [k]: v });
            setErrors({ ...errors, [k]: "" });
          }}
        />
        {editing && docs.length > 0 && (
          <div className="mt-6 flex flex-col gap-3">
            <p className="type-body-m text-mck-navy-80">
              Upload a missing document or replace one yourself.
            </p>
            <StepCards asks={[]} docs={docs} showProblems={false} />
          </div>
        )}
      </div>
    </Panel>
  );
}
