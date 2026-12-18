// A set of answers as a two-column summary. In edit mode each answer becomes an input.
// Every review in the portal uses this, so a part always reads and edits the same way.

import { useState } from "react";
import { TextField } from "@onboard/ui";
import type { Ask } from "../types";
import { FieldHint } from "../ui/common";
import { PreviewButton } from "../ui/preview";
import { Dropdown, Tiles } from "./Quiz";

export interface AnswerRow {
  key: string;
  label: string;
  value: string;
  /** Set for questions, so they can be edited. Documents have none. */
  ask?: Ask;
  /** Set for an uploaded document, so it can be previewed. */
  preview?: { title: string; fileName: string };
}

function Grid({
  rows,
  editing,
  drafts,
  errors,
  onDraft,
}: {
  rows: AnswerRow[];
  editing: boolean;
  drafts: Record<string, string>;
  errors: Record<string, string>;
  onDraft: (key: string, value: string) => void;
}) {
  // A wrong entry shows as soon as the person leaves the field, before they save.
  const [left, setLeft] = useState<Record<string, boolean>>({});
  const live = (r: AnswerRow): string | undefined => {
    const v = drafts[r.key];
    if (!left[r.key] || v === undefined || !v.trim()) return undefined;
    return r.ask?.validate?.(v) ?? undefined;
  };
  return (
    // Reading: two columns. Editing: one column of equal-width fields with labels above, so
    // inputs of different heights never sit ragged side by side.
    <dl
      className={editing ? "flex max-w-md flex-col gap-6" : "grid gap-x-8 gap-y-4 sm:grid-cols-2"}
    >
      {rows.map((r) =>
        editing && r.ask ? (
          <div key={r.key} className="w-full min-w-0">
            {r.ask.type === "text" ? (
              <>
                <FieldHint htmlFor={`ov-${r.key}`}>{r.label}</FieldHint>
                <TextField
                  id={`ov-${r.key}`}
                  label={r.label}
                  labelHidden
                  value={drafts[r.key] ?? r.value}
                  errorText={errors[r.key] || live(r)}
                  onBlur={() => setLeft((l) => ({ ...l, [r.key]: true }))}
                  onChange={(e) => onDraft(r.key, e.target.value)}
                />
              </>
            ) : r.ask.type === "radio" ? (
              <Tiles
                showLabel
                ask={r.ask}
                value={drafts[r.key] ?? r.value}
                error={errors[r.key] || live(r)}
                onChange={(v) => onDraft(r.key, v)}
              />
            ) : (
              <Dropdown
                ask={r.ask}
                value={drafts[r.key] ?? r.value}
                error={errors[r.key] || live(r)}
                onChange={(v) => onDraft(r.key, v)}
              />
            )}
          </div>
        ) : (
          <div key={r.key} className="min-w-0">
            <dt className="type-body-s text-content-muted">{r.label}</dt>
            <dd
              className={
                r.value
                  ? "text-content-brand break-words font-semibold"
                  : "text-content-muted italic"
              }
            >
              {r.value || (r.preview ? "Not uploaded yet" : "Not answered yet")}
            </dd>
            {r.preview && r.value && (
              <PreviewButton title={r.preview.title} fileName={r.preview.fileName} />
            )}
          </div>
        ),
      )}
    </dl>
  );
}

export function AnswerGrid(props: Parameters<typeof Grid>[0]) {
  return <Grid {...props} />;
}
