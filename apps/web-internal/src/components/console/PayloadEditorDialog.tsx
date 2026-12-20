import type { WfEventAccepted } from "@mckesson/api-types";
import { Modal } from "@mckesson/ui";
import { useMemo, useState } from "react";
import { newDedupeKey } from "../../lib/consolePayloads";
import { ConsoleError, useSendEvent } from "../../lib/wfConsoleApi";
import { ConsoleButton, errorText } from "./consoleParts";

const hasDedupeKey = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && "dedupe_key" in value;

export interface PayloadEditorProps {
  open: boolean;
  title: string;
  /** Built once by the opener, when the dialog opens: the dialog keeps the first one, so Reset
   *  brings back the payload (and the dedupe key) the person was first shown. */
  payload: object;
  onClose: () => void;
  /** Called with the worker's answer once the event was accepted; the dialog then closes. */
  onSent?: (accepted: WfEventAccepted) => void;
}

type Parsed = { ok: true; value: unknown } | { ok: false; error: string };

function parse(text: string): Parsed {
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch (error) {
    return { ok: false, error: errorText(error) };
  }
}

/** The whole event, exactly as it is sent to POST /events: edit anything, then fire it.
 *  Once the event is accepted the dialog closes: a second event is a new dialog and a new dedupe
 *  key, never a silent repeat. A failed send leaves the dialog open with the same payload, so a
 *  retry is the same event (the runner drops a duplicate by its dedupe key). */
export function PayloadEditorDialog({ open, title, payload, onClose, onSent }: PayloadEditorProps) {
  const [original] = useState(() => JSON.stringify(payload, null, 2));
  const [text, setText] = useState(original);
  const [result, setResult] = useState<string | null>(null);
  const send = useSendEvent();
  const parsed = useMemo(() => parse(text), [text]);
  const bytes = useMemo(() => new Blob([text]).size, [text]);

  // The text of a send whose outcome is unknown (network error, an unreadable answer, a 5xx):
  // the runner may already have accepted it.
  const [unsure, setUnsure] = useState<string | null>(null);

  async function fire() {
    if (!parsed.ok) return;
    let value = parsed.value;
    if (unsure !== null && text !== unsure && hasDedupeKey(value)) {
      // The person edited the event after an unsure send: it is a different event, so it must
      // not be dropped as a duplicate of the first one.
      value = { ...value, dedupe_key: newDedupeKey() };
      setText(JSON.stringify(value, null, 2));
    }
    setResult("Sending...");
    let accepted: WfEventAccepted;
    try {
      accepted = await send.mutateAsync(value);
    } catch (error) {
      const refused = error instanceof ConsoleError && error.status >= 400 && error.status < 500;
      if (refused) {
        setUnsure(null);
        setResult(errorText(error));
      } else {
        setUnsure(JSON.stringify(value, null, 2));
        setResult(
          `${errorText(error)}. The runner may already have accepted this event: if you edit it, it is sent with a new dedupe_key; sent as it is, the runner drops a duplicate.`,
        );
      }
      return;
    }
    // Outside the send's try: a failure in the opener's handler is not a failed send. The event
    // was accepted, so the dialog closes either way.
    try {
      onSent?.(accepted);
    } catch {
      // The opener's problem (its screen refreshes by itself a moment later).
    }
    onClose();
  }

  const closeIfIdle = () => {
    if (!send.isPending) onClose();
  };

  return (
    <Modal
      open={open}
      onClose={closeIfIdle}
      title={title}
      description="POST /events — edit anything, then fire it"
      align="start"
    >
      <p className="text-slate-80 mb-2 max-w-[70ch] text-sm">
        Staff only. The event acts on the onboarding id written in it: check that id before you
        fire. The runner and the staff BFF decide who may send it.
      </p>
      <textarea
        aria-label="Event payload"
        spellCheck={false}
        value={text}
        onChange={(event) => setText(event.target.value)}
        className="border-slate-40 h-80 w-[min(70ch,80vw)] rounded border p-2 font-mono text-xs"
      />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <ConsoleButton
          onClick={() => {
            if (parsed.ok) setText(JSON.stringify(parsed.value, null, 2));
          }}
        >
          Format
        </ConsoleButton>
        <ConsoleButton onClick={() => setText(original)}>Reset</ConsoleButton>
        <ConsoleButton primary disabled={!parsed.ok || send.isPending} onClick={() => void fire()}>
          Fire this payload
        </ConsoleButton>
        <ConsoleButton disabled={send.isPending} onClick={closeIfIdle}>
          Close
        </ConsoleButton>
        <span className={"text-sm " + (parsed.ok ? "text-slate-80" : "text-error-text")}>
          {parsed.ok
            ? `Valid JSON, ${bytes} bytes. This is exactly what is sent.`
            : `Not valid JSON: ${parsed.error}`}
        </span>
      </div>
      {result ? (
        <div role="status" className="bg-slate-10 mt-2 rounded p-2 font-mono text-xs">
          {result}
        </div>
      ) : null}
    </Modal>
  );
}
