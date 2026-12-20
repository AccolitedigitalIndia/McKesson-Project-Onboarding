import { useState, type ReactNode } from "react";
import { ConsoleError, DRAFT_IN_REVIEW_TEXT, isDraftInReview } from "../../lib/wfConsoleApi";
import { errorText, inputClass } from "./consoleParts";

// Small pieces the Configurator Engine tab's editors share.

/** What a failed save says next to its button: the HTTP status and the engine's message. */
export function failureText(error: unknown): string {
  if (isDraftInReview(error)) return DRAFT_IN_REVIEW_TEXT;
  return error instanceof ConsoleError ? `HTTP ${error.status} ${error.message}` : errorText(error);
}

export interface Note {
  text: string;
  bad: boolean;
}

/** The "Saved." / error line beside a Save button, and the runner of a save that fills it. */
export function useNote() {
  const [note, setNote] = useState<Note | null>(null);
  const run = async (save: () => Promise<unknown>): Promise<void> => {
    try {
      await save();
      setNote({ text: "Saved.", bad: false });
    } catch (error) {
      setNote({ text: failureText(error), bad: true });
    }
  };
  return { note, setNote, run };
}

export function NoteText({ note }: { note: Note | null }) {
  if (!note) return null;
  return (
    <span
      role={note.bad ? "alert" : "status"}
      className={note.bad ? "text-error-text" : "text-slate-80"}
    >
      {note.text}
    </span>
  );
}

/** A JSON value as the text the person edits. */
export const jsonText = (value: unknown): string => JSON.stringify(value ?? null, null, 1);

/** The text back as a value, or `undefined` when it is not JSON. */
export function parseJson(text: string): { value: unknown } | undefined {
  try {
    return { value: JSON.parse(text) as unknown };
  } catch {
    return undefined;
  }
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="my-2 block">
      <div className="text-slate-80 text-sm">{label}</div>
      {children}
    </label>
  );
}

export function JsonBox({
  label,
  value,
  onChange,
  readOnly,
  rows = 5,
}: {
  label: string;
  value: string;
  onChange: (next: string) => void;
  readOnly: boolean;
  rows?: number;
}) {
  return (
    <Field label={label}>
      <textarea
        value={value}
        readOnly={readOnly}
        spellCheck={false}
        rows={rows}
        onChange={(event) => onChange(event.target.value)}
        className={inputClass + " w-full font-mono text-xs"}
      />
    </Field>
  );
}
