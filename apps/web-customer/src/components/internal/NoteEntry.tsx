import { useState, type FormEvent } from "react";
import { PrimaryButton } from "../common";
import { appendNote, type CommEntry } from "../../lib/internal/mockComms";

// M1.6 note entry form. Adds an internal-only note to a customer's
// communications log. PoC-scope: appends to the in-memory STORE in
// mockComms.ts; entries persist for the SPA session only.

const MAX_LENGTH = 1000;

interface NoteEntryProps {
  customerId: string;
  /** Author shown on the entry. Defaults to "McKesson team" for the PoC; */
  /** real impl will read this from the authed user. */
  author?: string;
  onSubmitted?: (entry: CommEntry) => void;
}

export function NoteEntry({ customerId, author = "McKesson team", onSubmitted }: NoteEntryProps) {
  const [body, setBody] = useState("");
  const trimmed = body.trim();
  const isValid = trimmed.length > 0 && trimmed.length <= MAX_LENGTH;

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!isValid) return;
    const entry = appendNote(customerId, trimmed, author);
    setBody("");
    onSubmitted?.(entry);
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-card border-border bg-surface flex flex-col gap-3 border p-6"
      aria-label="Add internal note"
    >
      <label htmlFor="note-entry-body" className="text-text-primary text-sm font-semibold">
        Add internal note
      </label>
      <textarea
        id="note-entry-body"
        value={body}
        onChange={(e) => setBody(e.target.value)}
        rows={3}
        maxLength={MAX_LENGTH}
        placeholder="Visible to the McKesson team only. The customer will not see this."
        className="rounded-input border-border focus:border-primary focus:ring-primary text-text-primary resize-y border bg-white px-3 py-2 text-sm focus:outline-none focus:ring-1"
      />
      <div className="flex items-center justify-between gap-3">
        <span className="text-text-secondary text-xs">
          {trimmed.length}/{MAX_LENGTH}
        </span>
        <PrimaryButton type="submit" disabled={!isValid}>
          Add note
        </PrimaryButton>
      </div>
    </form>
  );
}
