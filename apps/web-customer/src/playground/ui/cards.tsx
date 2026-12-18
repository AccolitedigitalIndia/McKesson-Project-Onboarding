// The two cards the whole wizard is made of: a question (AskCard) and an upload slot (DocCard).
// Each has one info button (tip, where to look, example). Delegation is per section, not per card.

import { useEffect, useId, useRef, useState } from "react";
import { Alert, Button, TextField } from "@onboard/ui";
import { Choice, ChoiceGroup } from "./Choice";
import { effectiveDoc, type CoreState } from "../derive";
import type { Answer, Ask, DocSlot } from "../types";
import { usePlayground } from "../state";
import { PreviewButton, rememberFile } from "./preview";
import { cx, DocGlyph, FieldHint, HelpTip, StatusChip, UploadGlyph } from "./common";

export interface Problem {
  message: string;
  /** Only blockers stop Continue. Others are listed on the Review step. */
  blocker: boolean;
  /** Not an error: something left blank or unconfirmed. Listed on Review, never shown in red. */
  soft?: boolean;
}

export function askProblem(ask: Ask, answer: Answer | undefined): Problem | null {
  if (answer?.state === "dontHave") return null;
  const value = answer?.value ?? "";
  if (!value.trim()) {
    if (!ask.required) return null;
    return { message: "Not answered yet. You can finish this later.", blocker: false, soft: true };
  }
  if (ask.later && value === ask.later.option)
    return {
      message: "Not issued yet. Come back and add it once you have it.",
      blocker: false,
      soft: true,
    };
  const bad = ask.validate?.(value);
  if (bad) return { message: bad, blocker: Boolean(ask.blocker) };
  if (answer?.state === "prefilled")
    return { message: "Confirm this, or make a change.", blocker: false, soft: true };
  return null;
}

export function AskCard({
  ask,
  answer,
  showProblems,
  onChange,
}: {
  ask: Ask;
  answer: Answer | undefined;
  showProblems: boolean;
  onChange: (a: Answer) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const focusNext = useRef(false);
  const [touched, setTouched] = useState(false);
  const state = answer?.state;
  const value = answer?.value ?? "";

  useEffect(() => {
    if (focusNext.current && state === "changed") {
      focusNext.current = false;
      inputRef.current?.focus();
    }
  }, [state]);

  const problem = askProblem(ask, answer);
  const visibleProblem =
    problem && !problem.soft && (showProblems || (touched && state !== "prefilled"))
      ? problem
      : null;
  const headingId = useId();

  function set(v: string) {
    onChange({
      value: v,
      state: state === "prefilled" || state === "changed" ? "changed" : "answered",
    });
  }

  return (
    <div
      role="group"
      aria-labelledby={headingId}
      className={cx(
        "flex flex-col gap-3 rounded-xl bg-white p-5 shadow-[0_2px_4px_rgba(20,51,89,0.06)]",
        visibleProblem?.blocker && "ring-border-error ring-2",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-col gap-1">
          <h3 id={headingId} className="text-content-brand pt-0.5 text-base font-semibold">
            {ask.label}
          </h3>
        </div>
        <div className="-mr-2.5 -mt-2.5 flex shrink-0 items-center">
          <HelpTip
            text={[
              ask.help.tip,
              ask.help.where.length ? `Where to look: ${ask.help.where.join("; ")}.` : "",
              `Example: ${ask.help.example}`,
            ]
              .filter(Boolean)
              .join(" ")}
            label={ask.label}
          />
        </div>
      </div>

      {state === "prefilled" ? (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-xl bg-[#f2f8fc] px-4 py-3">
          <div className="min-w-0">
            <p className="text-content-brand text-base font-semibold">{value}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              onClick={() => {
                const bad = ask.validate?.(value);
                if (bad) {
                  focusNext.current = true;
                  setTouched(true);
                  onChange({ value, state: "changed" });
                } else onChange({ value, state: "confirmed" });
              }}
            >
              Confirm
            </Button>
            <Button
              variant="secondary"
              onClick={() => {
                focusNext.current = true;
                onChange({ value, state: "changed" });
              }}
            >
              Make change
            </Button>
          </div>
        </div>
      ) : ask.type === "text" ? (
        <div>
          <FieldHint htmlFor={`ask-${ask.id}`}>{ask.fieldLabel ?? ask.placeholder}</FieldHint>
          <TextField
            ref={inputRef}
            id={`ask-${ask.id}`}
            label={ask.label}
            labelHidden
            aria-label={ask.label}
            value={value}
            onChange={(e) => set(e.target.value)}
            onBlur={() => setTouched(true)}
            errorText={visibleProblem?.message}
            status={state === "confirmed" ? "valid" : undefined}
          />
        </div>
      ) : (
        <ChoiceGroup
          name={`ask-${ask.id}`}
          legend={ask.label}
          hideLegend
          value={value || null}
          onChange={set}
          errorText={visibleProblem?.message}
          row={(ask.options ?? []).length <= 4 && (ask.options ?? []).every((o) => o.length <= 24)}
        >
          {(ask.options ?? []).map((o) => (
            <Choice key={o} value={o} title={o} />
          ))}
        </ChoiceGroup>
      )}

      {state === "changed" && ask.prefill && (
        <p className="type-body-s text-content-muted">Updated. Thanks.</p>
      )}
    </div>
  );
}

const FILE_TYPES = ["pdf", "png", "jpg", "jpeg", "tif", "tiff"];
const MAX_MB = 10;

/** Plain-language reason a file cannot be used, or "" when it is fine. */
export function fileProblem(name: string, bytes: number): string {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (!FILE_TYPES.includes(ext))
    return `This is a .${ext || "unknown"} file. Upload a PDF, PNG, JPG or TIFF.`;
  if (bytes === 0) return "This file is empty. Choose the file again.";
  if (bytes > MAX_MB * 1024 * 1024) return `This file is over ${MAX_MB} MB. Upload a smaller scan.`;
  return "";
}

/** Words in a file name that give away which document it is. */
const DOC_WORDS: Record<string, string[]> = {
  pl: ["profit", "loss", "balance", "p&l", "pl-", "pl."],
  ar: ["aging", "receivable"],
  wholesaler: ["wholesaler", "statement"],
  usageDoc: ["usage", "drug-list", "druglist", "drug list"],
  voided: ["void", "check", "cheque", "bank-letter", "bank letter"],
  licenseCopy: ["license", "licence"],
  deaCopy: ["dea"],
  attestation: ["attest"],
  lineOfCredit: ["line-of-credit", "line of credit", "loc"],
  businessBank: ["bank-statement", "bank statement"],
  taxReturns: ["tax-return", "tax return", "1040", "1120", "1065"],
  taxExemptCert: ["exempt", "resale"],
};

/** Automatic check: does the file name look like a different document than this slot? */
export function docMismatch(slot: DocSlot, fileName: string, all: DocSlot[]): string {
  const n = fileName.toLowerCase();
  const hits = (id: string) => (DOC_WORDS[id] ?? []).some((w) => n.includes(w)) || n.startsWith(id);
  if (hits(slot.id)) return "";
  const other = all.find((d) => d.id !== slot.id && hits(d.id));
  return other
    ? `This looks like your “${other.title}”, not “${slot.title}”. Choose the right file and try again.`
    : "";
}

export function DocCard({
  slot,
  core,
  onFile,
  allSlots = [],
}: {
  slot: DocSlot;
  core: CoreState;
  onFile: (fileName: string) => void;
  /** Every slot, so a wrong document can be named. */
  allSlots?: DocSlot[];
}) {
  const { s: play } = usePlayground();
  const wrongDoc = play.scenarios.wrongDoc;
  const [checking, setChecking] = useState(false);
  /** Checks type, size and whether it is the right document, then files it. */
  function receive(name: string, bytes: number) {
    const bad = fileProblem(name, bytes) || docMismatch(slot, name, allSlots);
    setFileError(bad);
    if (bad) return;
    setChecking(true);
    window.setTimeout(() => {
      setChecking(false);
      onFile(name);
    }, 900);
  }
  const doc = effectiveDoc(core, slot.id);
  const input = useRef<HTMLInputElement>(null);
  const headingId = useId();
  const [fileError, setFileError] = useState("");
  // Playground control "Uploads are the wrong document" shows the error state on every card.
  // Only a card with nothing on file yet: the error follows an upload that was just turned away.
  const demoOther =
    wrongDoc && doc.status === "none" ? allSlots.find((d) => d.id !== slot.id) : undefined;
  const shownError = demoOther
    ? `This looks like your \u201c${demoOther.title}\u201d, not \u201c${slot.title}\u201d. Choose the right file and try again.`
    : fileError;
  const status =
    doc.status === "rejected" || shownError
      ? "Waiting on you"
      : doc.status === "pending"
        ? "Waiting on McKesson"
        : doc.status === "flagged"
          ? "In progress"
          : "Not started";
  return (
    <div
      role="group"
      aria-labelledby={headingId}
      className="flex flex-col gap-3 rounded-xl bg-white p-5 shadow-[0_2px_4px_rgba(20,51,89,0.06)]"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-col gap-1">
          <h3 id={headingId} className="type-body-l text-content-brand font-semibold">
            {slot.title}
          </h3>
          <p className="type-body-m text-mck-navy-80">{slot.what}</p>
        </div>
        <div className="flex items-center gap-1">
          <StatusChip status={status} />
          <HelpTip
            text={`Why we ask: ${slot.why} Period: ${slot.period}. Where to find it: ${slot.where} Example: ${slot.example}`}
            label={slot.title}
          />
        </div>
      </div>

      {doc.status === "rejected" && (
        <Alert type="error" title="This file did not work">
          {doc.reason}
        </Alert>
      )}
      {checking && (
        <p role="status" className="type-body-m text-content-brand">
          Checking your file…
        </p>
      )}
      {shownError && (
        <Alert type="error" title="We could not use that file">
          {shownError}
        </Alert>
      )}
      {doc.status === "pending" && (
        <div className="flex flex-wrap items-center gap-x-4">
          <p className="type-body-m text-content-brand flex items-center gap-2">
            <DocGlyph /> <span>{doc.fileName}</span>
            <span className="text-content-muted">
              {demoOther
                ? "· Not the right document"
                : "· Checked, looks right. Pending McKesson review"}
            </span>
          </p>
          {doc.fileName && <PreviewButton title={slot.title} fileName={doc.fileName} />}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <input
          ref={input}
          type="file"
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) {
              // Playground control "Uploads are the wrong document": treat the file as another form.
              const other = wrongDoc ? allSlots.find((d) => d.id !== slot.id) : undefined;
              const name = other ? `${other.id}-${f.name}` : f.name;
              rememberFile(name, f);
              receive(name, f.size);
            }
            e.target.value = "";
          }}
        />
        <Button chevron={undefined} onClick={() => input.current?.click()}>
          <UploadGlyph size={16} />
          {doc.status === "none" || doc.status === "flagged" ? "Choose file" : "Replace file"}
          <span className="sr-only"> for {slot.title}</span>
        </Button>
      </div>
    </div>
  );
}
