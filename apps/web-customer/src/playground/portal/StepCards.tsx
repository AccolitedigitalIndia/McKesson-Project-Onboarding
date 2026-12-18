// Renders the questions and document slots for a set of steps. The wizard and the
// "My tasks" detail screens both use it, so every role sees the same cards.

import type { Answers, Ask, DocSlot } from "../types";
import { ASKS, DOCS } from "../data/journey";
import type { StepId } from "../types";
import { askProblem, AskCard, DocCard } from "../ui/cards";
import { usePlayground } from "../state";

export function asksFor(stepIds: StepId[], answers: Answers, page?: string): Ask[] {
  return ASKS.filter(
    (a) =>
      stepIds.includes(a.stepId) && (!page || a.page === page) && (!a.showIf || a.showIf(answers)),
  );
}

export function docsFor(stepIds: StepId[], answers: Answers, page?: string): DocSlot[] {
  return DOCS.filter(
    (d) =>
      stepIds.includes(d.stepId) && (!page || d.page === page) && (!d.showIf || d.showIf(answers)),
  );
}

export function blockersIn(asks: Ask[], answers: Answers): Ask[] {
  return asks.filter((a) => askProblem(a, answers[a.id])?.blocker);
}

export function StepCards({
  asks,
  docs,
  showProblems,
}: {
  asks: Ask[];
  docs: DocSlot[];
  showProblems: boolean;
}) {
  const { s, setAnswer, setDoc } = usePlayground();
  return (
    <div className="flex flex-col gap-3 rounded-[20px] bg-[rgba(182,226,250,0.24)] p-3 sm:p-5">
      {asks.map((a) => (
        <AskCard
          key={a.id}
          ask={a}
          answer={s.answers[a.id]}
          showProblems={showProblems}
          onChange={(ans) => setAnswer(a.id, ans)}
        />
      ))}
      {docs.map((d) => (
        <DocCard
          key={d.id}
          slot={d}
          core={s}
          allSlots={DOCS}
          onFile={(fileName) => setDoc(d.id, { status: "pending", fileName, reuploaded: true })}
        />
      ))}
    </div>
  );
}
