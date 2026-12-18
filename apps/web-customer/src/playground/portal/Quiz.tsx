// The quiz-style flow for a page of questions, the way TurboTax does it:
//  - Information we already hold is a review ("From McKesson records") with an edit icon on each
//    card. Customers just look, then use the one "Confirm all and continue".
//  - Every other question gets its own screen: a tile picks the answer (or one large field),
//    Next moves on, Back is always there, and "Question 2 of 6" says where you are.

import { useEffect, useRef, useState } from "react";
import { Alert, Button, TextField } from "@onboard/ui";
import { Choice, ChoiceGroup } from "../ui/Choice";
import type { WizardPage } from "../data/journey";
import { usePlayground } from "../state";
import type { Answer, Ask } from "../types";
import { askProblem } from "../ui/cards";
import { cx, FieldHint, FOCUS, HelpTip, PageHeading, PageIntro, TopLabel } from "../ui/common";
import { AnswerGrid } from "./AnswerGrid";
import { asksFor } from "./StepCards";

type Screen = { kind: "review"; asks: Ask[] } | { kind: "question"; ask: Ask };

export function screensFor(asks: Ask[]): Screen[] {
  const held = asks.filter((a) => a.prefill);
  const questions = asks.filter((a) => !a.prefill);
  // One pre-filled answer is just a question with the answer already chosen, not a summary.
  return [
    ...(held.length > 1 ? [{ kind: "review" as const, asks: held }] : []),
    ...(held.length === 1 ? [{ kind: "question" as const, ask: held[0] }] : []),
    ...questions.map((ask) => ({ kind: "question" as const, ask })),
  ];
}

function nextState(a: Answer | undefined): Answer["state"] {
  return a?.state === "prefilled" || a?.state === "changed" || a?.state === "confirmed"
    ? "changed"
    : "answered";
}

const OTHER = "Other";
const hasOther = (ask: Ask) => (ask.options ?? []).includes(OTHER);
const isOther = (v: string) => v === OTHER || v.startsWith(`${OTHER}: `);
const otherDetail = (v: string) => (v.startsWith(`${OTHER}: `) ? v.slice(OTHER.length + 2) : "");
/** "Other" picked but nothing typed. */
export const otherMissing = (ask: Ask, v: string) =>
  hasOther(ask) && isOther(v) && !otherDetail(v).trim();

/** The text box that opens when "Other" is picked. */
function OtherField({
  ask,
  value,
  onChange,
  error,
  inputRef,
}: {
  ask: Ask;
  value: string;
  onChange: (v: string) => void;
  error?: string;
  inputRef?: React.Ref<HTMLInputElement>;
}) {
  return (
    <div className="w-full max-w-sm">
      <TopLabel id={`other-${ask.id}`} label="Tell us what it is">
        <TextField
          ref={inputRef}
          id={`other-${ask.id}`}
          label="Tell us what it is"
          labelHidden
          value={otherDetail(value)}
          onChange={(e) => onChange(e.target.value ? `${OTHER}: ${e.target.value}` : OTHER)}
          errorText={error}
        />
      </TopLabel>
    </div>
  );
}

export function Tiles({
  ask,
  value,
  onChange,
  error,
  showLabel,
}: {
  /** Show the question above the choices (used when editing in place). */
  showLabel?: boolean;
  ask: Ask;
  value: string;
  onChange: (v: string) => void;
  error?: string;
}) {
  const other = hasOther(ask) && isOther(value);
  const current = (other ? OTHER : value) || null;
  return (
    <div className="flex flex-col gap-3">
      <ChoiceGroup
        name={`quiz-${ask.id}`}
        legend={ask.label}
        hideLegend={!showLabel}
        value={current}
        onChange={onChange}
        errorText={other && otherMissing(ask, value) ? undefined : error}
      >
        {(ask.options ?? []).map((o) => (
          <Choice key={o} value={o} title={o} />
        ))}
      </ChoiceGroup>
      {other && <OtherField ask={ask} value={value} onChange={onChange} error={error} />}
      {ask.later && value === ask.later.option && <Alert type="info">{ask.later.text}</Alert>}
    </div>
  );
}

/** A compact dropdown for editing one answer in place, the way TurboTax edits a single value. */
export function Dropdown({
  ask,
  value,
  onChange,
  error,
}: {
  ask: Ask;
  value: string;
  onChange: (v: string) => void;
  error?: string;
}) {
  const id = `dd-${ask.id}`;
  const other = hasOther(ask) && isOther(value);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex w-full max-w-sm flex-col gap-1">
        <label htmlFor={id} className="type-body-s text-(--field-label)">
          {ask.label}
        </label>
        <div className="relative">
          <select
            id={id}
            value={other ? OTHER : value}
            onChange={(e) => onChange(e.target.value)}
            className={cx(
              "border-border-default bg-surface-default text-content-brand type-body-m min-h-11 w-full cursor-pointer appearance-none truncate rounded-xl border py-2 pl-4 pr-11",
              FOCUS,
            )}
          >
            {(ask.options ?? []).map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
          <svg
            viewBox="0 0 24 24"
            className="text-content-brand pointer-events-none absolute right-4 top-1/2 size-5 -translate-y-1/2"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
        </div>
      </div>
      {other && <OtherField ask={ask} value={value} onChange={onChange} error={error} />}
    </div>
  );
}

/** One group of pre-filled answers, shown as a summary with one Edit. */
function HeldGroup({
  subhead,
  asks,
  editing,
  setEditing,
  check,
}: {
  subhead: string;
  asks: Ask[];
  editing: boolean;
  setEditing: (on: boolean) => void;
  /** Bumps when Confirm all found something to fix, so the errors show. */
  check: number;
}) {
  const { s, setAnswer } = usePlayground();
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const rows = asks.map((a) => ({
    key: a.id,
    label: a.label,
    value: s.answers[a.id]?.value ?? a.prefill?.value ?? "",
    ask: a,
  }));

  function problem(a: Ask, v: string): string {
    if (!v.trim()) return "Add an answer or keep what we have.";
    if (otherMissing(a, v)) return "Tell us what it is.";
    return a.validate?.(v) ?? "";
  }

  useEffect(() => {
    if (!check) return;
    const bad: Record<string, string> = {};
    for (const r of rows) {
      const m = problem(r.ask, drafts[r.key] ?? r.value);
      if (m) bad[r.key] = m;
    }
    setErrors(bad);
  }, [check]);

  function save() {
    const bad: Record<string, string> = {};
    for (const r of rows) {
      const v = drafts[r.key];
      if (v === undefined) continue;
      const m = problem(r.ask, v);
      if (m) bad[r.key] = m;
    }
    if (Object.keys(bad).length) {
      setErrors(bad);
      return;
    }
    for (const r of rows) {
      const v = drafts[r.key];
      if (v !== undefined && v !== r.value) setAnswer(r.key, { value: v, state: "changed" });
    }
    setDrafts({});
    setErrors({});
    setEditing(false);
  }

  return (
    <section
      aria-label={subhead}
      className="border-border-default flex flex-col gap-4 rounded-2xl border bg-white p-4 sm:max-w-3xl sm:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="type-h5 text-content-brand">{subhead}</h2>
        {editing ? (
          <div className="flex flex-wrap gap-2">
            <Button onClick={save}>Save</Button>
            <Button
              variant="secondary"
              onClick={() => {
                setDrafts({});
                setErrors({});
                setEditing(false);
              }}
            >
              Cancel
            </Button>
          </div>
        ) : (
          <Button variant="secondary" onClick={() => setEditing(true)}>
            Edit<span className="sr-only"> {subhead}</span>
          </Button>
        )}
      </div>
      <div className="border-border-default border-t pt-4">
        <AnswerGrid
          rows={rows}
          editing={editing}
          drafts={drafts}
          errors={errors}
          onDraft={(k, v) => {
            setDrafts({ ...drafts, [k]: v });
            setErrors({ ...errors, [k]: "" });
          }}
        />
      </div>
    </section>
  );
}

export function QuizFlow({
  page,
  start,
  sectionTitle,
  headingLevel = 1,
  onBackOut,
  onFinish,
  finishLabel = "Next",
  anyPage,
}: {
  page: WizardPage;
  /** Ask every question of the page's steps, not only those tagged with this page. */
  anyPage?: boolean;
  /** Where to land: the first screen, or the last when the customer came back from the next page. */
  start: "first" | "last";
  /** The category title already shown above, so the first screen does not repeat it. */
  sectionTitle?: string;
  headingLevel?: 1 | 2;
  /** Back from the first screen. */
  onBackOut: () => void;
  /** Next from the last screen. */
  onFinish: () => void;
  finishLabel?: string;
}) {
  const { s, setAnswer } = usePlayground();
  const asks = asksFor(page.stepIds, s.answers, anyPage ? undefined : page.id);
  const screens = screensFor(asks);
  const [idx, setIdx] = useState(start === "last" ? Math.max(screens.length - 1, 0) : 0);
  const [editingGroup, setEditingGroup] = useState<string | null>(null);
  const [check, setCheck] = useState(0);
  const [showError, setShowError] = useState(false);
  const heading = useRef<HTMLDivElement>(null);

  const at = Math.min(idx, Math.max(screens.length - 1, 0));
  const screen = screens[at];
  const questionCount = screens.filter((x) => x.kind === "question").length;
  const questionNo = screens.slice(0, at + 1).filter((x) => x.kind === "question").length;

  useEffect(() => {
    setShowError(false);
    heading.current?.focus();
  }, [at, page.id]);

  if (!screen) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading>{page.title}</PageHeading>
        <p className="type-body-l text-mck-navy-80">Nothing to answer here. Keep going.</p>
        <Row back={onBackOut} next={onFinish} nextLabel={finishLabel} />
      </div>
    );
  }

  const last = at === screens.length - 1;

  function advance() {
    if (last) onFinish();
    else setIdx(at + 1);
  }
  function back() {
    if (at === 0) onBackOut();
    else {
      setEditingGroup(null);
      setIdx(at - 1);
    }
  }

  function next() {
    if (screen.kind === "review") {
      let firstBad: string | null = null;
      for (const a of screen.asks) {
        const cur = s.answers[a.id];
        const value = cur?.value ?? a.prefill?.value ?? "";
        if (cur?.state === "changed") continue;
        if (a.validate?.(value)) {
          firstBad ??= a.id;
          continue;
        }
        if (cur?.state !== "confirmed") setAnswer(a.id, { value, state: "confirmed" });
      }
      if (firstBad) {
        setEditingGroup("all");
        setCheck((n) => n + 1);
        return;
      }
      advance();
      return;
    }
    // A skipped required question, or an answer that is wrong, stops here with the reason shown.
    if (questionError(screen.ask, s.answers[screen.ask.id])) {
      setShowError(true);
      return;
    }
    // Going on with a pre-filled answer confirms it.
    const cur = s.answers[screen.ask.id];
    if (cur?.state === "prefilled")
      setAnswer(screen.ask.id, { value: cur.value, state: "confirmed" });
    advance();
  }

  const label =
    screen.kind === "review"
      ? `${screen.asks.length} ${screen.asks.length === 1 ? "item" : "items"} to review`
      : `Question ${questionNo} of ${questionCount}`;

  return (
    <div className="flex flex-col gap-6">
      <PageIntro>{page.intro}</PageIntro>
      <div ref={heading} tabIndex={-1} className="flex flex-col gap-3 outline-none">
        <p
          className={
            screen.kind === "review" ? "sr-only" : "type-body-s text-content-muted font-semibold"
          }
          role="status"
        >
          {label}
        </p>
        {screen.kind === "review" ? (
          <>
            {page.title !== sectionTitle && (
              <PageHeading level={headingLevel}>{page.title}</PageHeading>
            )}
          </>
        ) : (
          <div className="flex items-start gap-1">
            <PageHeading level={sectionTitle ? 2 : headingLevel}>{screen.ask.label}</PageHeading>
            <div className="-mt-1 shrink-0">
              <HelpTip
                label={screen.ask.label}
                text={[
                  screen.ask.help.tip,
                  screen.ask.help.where.length
                    ? `Where to look: ${screen.ask.help.where.join("; ")}.`
                    : "",
                  screen.ask.help.example ? `Example: ${screen.ask.help.example}` : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
              />
            </div>
          </div>
        )}
      </div>

      {screen.kind === "review" ? (
        <HeldGroup
          subhead="What we have on file"
          asks={screen.asks}
          editing={editingGroup === "all"}
          setEditing={(on) => setEditingGroup(on ? "all" : null)}
          check={check}
        />
      ) : (
        <QuestionBody ask={screen.ask} showError={showError} />
      )}

      {screen.kind === "question" && (
        <p className="type-body-s text-content-muted max-w-xl">
          <span className="font-semibold">Why we ask: </span>
          {screen.ask.why}
        </p>
      )}

      <Row
        back={back}
        next={next}
        nextLabel={
          screen.kind === "review" ? "Confirm all and continue" : last ? finishLabel : "Next"
        }
      />
    </div>
  );
}

/** Why this question cannot be left yet: skipped when required, or answered wrongly. */
function questionError(ask: Ask, answer: Answer | undefined): string | undefined {
  if (answer?.state === "dontHave") return undefined;
  const value = answer?.value ?? "";
  if (!value.trim()) {
    if (!ask.required) return undefined;
    return ask.type === "text"
      ? `Enter ${(ask.fieldLabel ?? ask.placeholder ?? "an answer").toLowerCase()} to continue.`
      : "Choose an option to continue.";
  }
  if (otherMissing(ask, value)) return "Tell us what it is.";
  const problem = askProblem(ask, answer);
  return problem && !problem.soft ? problem.message : undefined;
}

function QuestionBody({ ask, showError }: { ask: Ask; showError: boolean }) {
  const { s, setAnswer } = usePlayground();
  const answer = s.answers[ask.id];
  const value = answer?.value ?? "";
  const [touched, setTouched] = useState(false);
  const problem = askProblem(ask, answer);
  // A wrong answer shows once the person leaves the field. A skipped required question
  // shows when they try to go on.
  const error = showError
    ? questionError(ask, answer)
    : problem && !problem.soft && touched
      ? problem.message
      : undefined;
  const set = (v: string) => setAnswer(ask.id, { value: v, state: nextState(answer) });

  return ask.type === "text" ? (
    <div className="max-w-xl [&_input]:min-h-16 [&_input]:text-xl">
      <FieldHint htmlFor={`quiz-${ask.id}`}>{ask.fieldLabel ?? ask.placeholder}</FieldHint>
      <TextField
        id={`quiz-${ask.id}`}
        label={ask.label}
        labelHidden
        aria-label={ask.label}
        value={value}
        onChange={(e) => set(e.target.value)}
        onBlur={() => setTouched(true)}
        errorText={error}
      />
    </div>
  ) : (
    <div>
      <Tiles ask={ask} value={value} onChange={set} error={error} />
    </div>
  );
}

export function Row({
  back,
  next,
  nextLabel,
}: {
  back: () => void;
  next: () => void;
  nextLabel: string;
}) {
  return (
    <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex items-center justify-between gap-3 border-t bg-white px-1 py-4">
      <Button variant="secondary" chevron="left" onClick={back}>
        Back
      </Button>
      <Button chevron="right" onClick={next}>
        {nextLabel}
      </Button>
    </div>
  );
}
