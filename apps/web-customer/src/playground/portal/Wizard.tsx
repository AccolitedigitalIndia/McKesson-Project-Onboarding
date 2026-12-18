// The guided wizard: six steps. Questions come one at a time, information we already hold is a
// review with "Confirm all", and every section opens with an owner box. Only blockers stop Next.

import { useEffect, useRef, useState } from "react";
import { Alert, Button, Modal } from "@onboard/ui";
import {
  ASKS,
  PAGES,
  PAGE_BY_ID,
  WIZARD_STEPS,
  signDocsFor,
  type WizardPage,
} from "../data/journey";
import { effectiveDoc, groupSignedCount, isSigned, stepStatus } from "../derive";

import { usePlayground } from "../state";
import type { StepId } from "../types";
import { askProblem } from "../ui/cards";
import { cx, FOCUS, PageIntro, Panel, SectionTitle, StatusChip } from "../ui/common";
import { AssignedSection } from "./AssignedSection";
import { OwnerBox, type OwnerPicker } from "./OwnerBox";
import {
  ALL_SECTIONS,
  ownerOf,
  ownerOfPage,
  ownerSummary,
  progressOfPages,
  scopeOfPage,
  stateOf,
} from "./owners";
import { QuizFlow } from "./Quiz";
import { Sign } from "./Sign";
import { ReviewRow } from "./ReviewRow";
import { SideRail, StepIcon } from "./SideRail";
import { TeamPage } from "./TeamPage";
import { StepCards, asksFor, docsFor } from "./StepCards";

function stepDone(step: number, s: ReturnType<typeof usePlayground>["s"]): boolean {
  const ids = PAGES.filter((p) => p.step === step).flatMap((p) => p.stepIds);
  if (step === WIZARD_STEPS.length - 1) return s.submitted;
  return ids.every((id) => {
    const v = stepStatus(id, s);
    return v === "Done" || v === "Waiting on McKesson";
  });
}

/** A part is done only when everything in it is answered or sent, never just because it was visited. */
function pageDone(s: ReturnType<typeof usePlayground>["s"], pg: WizardPage): boolean {
  if (pg.kind === "sign") return isSigned(s, pg.signDocId ?? "", pg.signGroup ?? "credit");
  const asks = pg.kind === "asks" ? asksFor(pg.stepIds, s.answers, pg.id) : [];
  const docs = pg.kind === "docs" ? docsFor(pg.stepIds, s.answers, pg.id) : [];
  if (asks.length + docs.length === 0) return false;
  const asksDone = asks.every((a) => {
    const ans = s.answers[a.id];
    if (a.later && ans?.value === a.later.option) return false;
    return !a.required || (Boolean(ans?.value.trim()) && ans?.state !== "prefilled");
  });
  const docsDone = docs.every((d) => effectiveDoc(s, d.id).status === "pending");
  return asksDone && docsDone;
}

function Rail({ page }: { page: WizardPage }) {
  const { s, go } = usePlayground();
  return (
    <SideRail
      title="Onboarding"
      ariaLabel="Onboarding steps"
      mobileLabel={`Step ${page.step + 1} of ${WIZARD_STEPS.length}: ${WIZARD_STEPS[page.step].title}`}
      items={WIZARD_STEPS.map((st, i) => {
        const active = i === page.step;
        const done =
          i === 0
            ? page.step > 0
            : i === WIZARD_STEPS.length - 1
              ? stepDone(i, s)
              : PAGES.filter((p) => p.step === i && p.id !== "sign-guarantee").every((p) =>
                  pageDone(s, p),
                );
        const pages = PAGES.filter((p) => p.step === i);
        return {
          key: st.title,
          label: st.title,
          active,
          state: done ? "Done" : active ? "In progress" : "Not started",
          onSelect: () => go({ name: "wizard", page: pages[0].id }),
        };
      })}
    />
  );
}

export function Wizard({ pageId }: { pageId: string }) {
  const { s, go, role, persona, assign, override, giveBack } = usePlayground();
  const page = PAGE_BY_ID[pageId] ?? PAGES[0];
  const idx = PAGES.findIndex((p) => p.id === page.id);
  const heading = useRef<HTMLDivElement>(null);
  const landAt = useRef<"first" | "last">("first");

  useEffect(() => {
    landAt.current = "first";
    if (page.kind !== "asks") heading.current?.focus();
  }, [page.id, page.kind]);

  const docs = page.kind === "docs" ? docsFor(page.stepIds, s.answers, page.id) : [];
  const sec = scopeOfPage(page.id);
  const signGroup = page.signGroup ?? "credit";
  const signerRole = signGroup === "gpo" ? "GPO signatory" : "Credit signatory";
  const signerOther =
    page.kind === "sign"
      ? s.contacts.find((c) => c.role === signerRole && c.name !== persona.name)
      : undefined;
  const signTaken = s.overridden.includes(page.id);
  const ownerC = sec ? ownerOfPage(s, page.id) : undefined;
  const handed = Boolean(sec && ownerC);
  const readOnly = handed;
  /** A part you own and have finished opens as a review you can edit, not the quiz again. */
  const reviewing = page.kind === "asks" && !readOnly && pageDone(s, page);
  const quiz = page.kind === "asks" && !readOnly && !reviewing;

  const first = idx === 0;
  const last = page.kind === "review";
  const stepPages = PAGES.filter((p) => p.step === page.step);
  const eyebrow = `Step ${page.step + 1} of ${WIZARD_STEPS.length} · ${WIZARD_STEPS[page.step].title}`;

  function toNext() {
    const n = PAGES[idx + 1];
    if (n) go({ name: "wizard", page: n.id });
  }
  function toBack() {
    const p = PAGES[idx - 1];
    if (p) {
      landAt.current = "last";
      go({ name: "wizard", page: p.id });
    }
  }
  function finishPage() {
    toNext();
  }

  const pageProgress = (() => {
    const { done, total } = progressOfPages(s, [page.id]);
    // Question pages already say "Question n of N", so only upload pages show a count.
    return page.kind === "docs" ? { done, total } : undefined;
  })();

  // Owner box details for this page.
  const you =
    page.kind === "sign" ? signTaken || !s.contacts.some((c) => c.role === signerRole) : !ownerC;
  let box: {
    title: string;
    name: string;
    role: string;
    status: ReturnType<typeof stateOf>;
  };
  if (page.kind === "team") {
    box = {
      title: "Your team",
      name: persona.name,
      role: "Practice lead",
      status: s.contacts.length ? "Done" : "Not started",
    };
  } else if (page.kind === "sign") {
    // Taking over moves the owner bubble to the person who took over.
    const signer = signTaken ? undefined : s.contacts.find((c) => c.role === signerRole);
    box = {
      title: page.title,
      name: signer ? signer.name : persona.name,
      role: signer ? signer.role : "Practice lead",
      status: pageDone(s, page) ? "Done" : "Not started",
    };
  } else if (page.kind === "review") {
    box = {
      title: "Review and submit",
      name: persona.name,
      role: "Practice lead",
      status: s.submitted ? "Done" : "In progress",
    };
  } else if (sec) {
    const { done, total } = progressOfPages(s, [page.id]);
    box = {
      title: page.title,
      name: ownerC ? ownerC.name : persona.name,
      role: ownerC ? ownerC.role : "Practice lead",
      status: stateOf(done, total),
    };
  } else {
    box = {
      title: page.title,
      name: persona.name,
      role: "Practice lead",
      status: "In progress",
    };
  }

  const picker: OwnerPicker | undefined =
    sec &&
    sec.eligible.length > 0 &&
    role === "primary" &&
    page.kind !== "team" &&
    page.kind !== "review"
      ? {
          value: ownerC?.id ?? "",
          onChange: (id) => assign(page.id, id || "self"),
          options: [
            { value: "", name: `${persona.name} (you)`, role: "Practice lead" },
            ...[...s.contacts]
              .sort(
                (x, y) =>
                  Number(sec.eligible.includes(y.role)) - Number(sec.eligible.includes(x.role)),
              )
              .map((c) => ({
                value: c.id,
                name: c.name,
                role: c.role,
                suggested: sec.eligible.includes(c.role),
              })),
          ],
        }
      : undefined;

  return (
    <div className="grid gap-8 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <aside className="lg:self-start">
        <Rail page={page} />
      </aside>

      <div className="flex min-w-0 max-w-4xl flex-col gap-6">
        <div className="flex flex-col gap-3">
          <OwnerBox
            title={page.title}
            eyebrow={eyebrow}
            progress={pageProgress}
            name={box.name}
            role={box.role}
            you={you}
            status={box.status}
            avatarClass={you ? persona.avatarClass : undefined}
            picker={picker}
            detail={
              s.overridden.includes(page.id)
                ? page.kind === "sign"
                  ? `You took over signing from ${box.name}.`
                  : "You edited this and submitted over the team member's answers."
                : undefined
            }
          >
            {stepPages.length > 1 && (
              <nav aria-label="Parts in this step">
                <ol className="flex gap-x-2 gap-y-1 max-sm:overflow-x-auto max-sm:pb-1 sm:flex-wrap">
                  {stepPages.map((p) => {
                    const here = p.id === page.id;
                    const passed = pageDone(s, p);
                    return (
                      <li key={p.id} className="max-sm:shrink-0">
                        <button
                          type="button"
                          aria-current={here ? "step" : undefined}
                          onClick={() => go({ name: "wizard", page: p.id })}
                          className={cx(
                            "type-body-s flex min-h-11 cursor-pointer items-center gap-2 rounded-full px-3",
                            // Phones: one slim row of pills that scrolls, no wrapped labels.
                            "max-sm:whitespace-nowrap",
                            here
                              ? "text-mck-blue-100 bg-[#f2f8fc] font-semibold"
                              : "text-content-muted hover:bg-[#f2f8fc]",
                            FOCUS,
                          )}
                        >
                          <StepIcon
                            state={
                              passed
                                ? "Done"
                                : progressOfPages(s, [p.id]).done > 0
                                  ? "In progress"
                                  : "Not started"
                            }
                            active={here}
                            size={18}
                          />
                          {p.title}
                          {passed && <span className="sr-only"> (done)</span>}
                        </button>
                      </li>
                    );
                  })}
                </ol>
              </nav>
            )}
          </OwnerBox>
        </div>

        {quiz ? (
          <QuizFlow
            key={page.id}
            page={page}
            start={landAt.current}
            sectionTitle={page.title}
            onBackOut={() => (first ? undefined : toBack())}
            onFinish={finishPage}
            finishLabel={last ? "Next" : "Next section"}
          />
        ) : (
          <>
            <div ref={heading} tabIndex={-1} className="flex flex-col gap-3 outline-none">
              <PageIntro>{page.intro}</PageIntro>
            </div>

            {reviewing && <AssignedSection page={page} />}
            {readOnly && page.kind !== "review" && page.kind !== "team" && sec && ownerC && (
              <AssignedSection page={page} owner={ownerC} />
            )}
            {!readOnly && page.kind === "docs" && sec && (
              <section
                aria-label={`${sec.title} documents`}
                className="border-border-default flex flex-col gap-4 rounded-3xl border p-4 sm:p-5"
              >
                <DocGroupHead
                  title={`${ownerC ? ownerC.name : "Your"} documents`}
                  owner={ownerC ? ownerC.name : persona.name}
                  sent={docs.filter((d) => effectiveDoc(s, d.id).status === "pending").length}
                  total={docs.length}
                />
                <StepCards asks={[]} docs={docs} showProblems={false} />
              </section>
            )}
            {page.kind === "sign" && page.signDocId && (
              <>
                {role === "primary" && signerOther && !signTaken && !pageDone(s, page) && (
                  <Panel className="flex flex-wrap items-center justify-between gap-4">
                    <div className="flex min-w-0 flex-col gap-1">
                      <h2 className="type-h5 text-content-brand">{signerOther.name} signs this</h2>
                      <p className="type-body-m text-mck-navy-80">
                        You are not the {signGroup === "gpo" ? "GPO" : "credit"} signatory, so it
                        goes to {signerOther.name}. If you would rather sign it yourself, you can
                        take it over.
                      </p>
                    </div>
                    <Button
                      variant="secondary"
                      onClick={() =>
                        override(
                          page.id,
                          page.title,
                          signerOther.name,
                          `You took over signing ${page.title} from ${signerOther.name}.`,
                        )
                      }
                    >
                      Take over and sign
                    </Button>
                  </Panel>
                )}
                {role === "primary" && signerOther && signTaken && !pageDone(s, page) && (
                  <Panel
                    tone="subtle"
                    className="flex flex-wrap items-center justify-between gap-3"
                  >
                    <p className="type-body-m text-mck-navy-80">
                      You are signing this for {signerOther.name}. Changed your mind? You can give
                      it back before you sign.
                    </p>
                    <Button
                      variant="secondary"
                      onClick={() => giveBack(page.id, page.title, signerOther.name)}
                    >
                      Give it back to {signerOther.name}
                    </Button>
                  </Panel>
                )}
                {(role !== "primary" || !signerOther || signTaken || pageDone(s, page)) && (
                  <Sign group={signGroup} docId={page.signDocId} embedded />
                )}
              </>
            )}
            {page.kind === "team" && <TeamPage />}
            {page.kind === "review" && <ReviewPage onBack={toBack} />}

            {!last && (
              <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex items-center justify-between gap-3 border-t bg-white px-1 py-4">
                {first ? (
                  <span />
                ) : (
                  <Button variant="secondary" chevron="left" onClick={toBack}>
                    Back
                  </Button>
                )}
                <Button chevron="right" onClick={finishPage}>
                  Next
                </Button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function DocGroupHead({
  title,
  owner,
  sent,
  total,
}: {
  title: string;
  owner: string;
  sent: number;
  total: number;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 className="type-h5 text-content-brand">{title}</h2>
        <p className="type-body-s text-content-muted">
          Owned by {owner} · {sent} of {total} sent
        </p>
      </div>
      <StatusChip status={stateOf(sent, total)} />
    </div>
  );
}

interface Issue {
  key: string;
  text: string;
  step: StepId;
  page: string;
  kind: "blocker" | "later";
}

function ReviewPage({ onBack }: { onBack: () => void }) {
  const { s, go, submit, persona } = usePlayground();
  const [done, setDone] = useState(false);
  const modalButton = useRef<HTMLButtonElement>(null);

  const [tried, setTried] = useState(0);
  const alertBox = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (tried) alertBox.current?.focus();
  }, [tried]);

  /** Wrong entries. They stop the submit until fixed. */
  const blockers: Issue[] = [];
  /** Left blank. The customer may submit anyway and finish later. */
  const missing: Issue[] = [];
  for (const a of ASKS.filter((x) => !x.showIf || x.showIf(s.answers))) {
    const ans = s.answers[a.id];
    const p = askProblem(a, ans);
    if (!p) continue;
    const who = ownerOfPage(s, a.page);
    const wrong = Boolean(ans?.value.trim() && a.validate?.(ans.value));
    const issue: Issue = {
      key: a.id,
      text: `${a.label}${who ? ` (${who.name})` : ""}: ${wrong || (a.later && ans?.value === a.later.option) ? p.message : ans?.value.trim() ? "Not confirmed yet." : "Not answered yet."}`,
      step: a.stepId,
      page: a.page,
      kind: wrong || (p.blocker && !who) ? "blocker" : "later",
    };
    if (issue.kind === "blocker" && !who) blockers.push(issue);
    else missing.push(issue);
  }
  for (const sec of ALL_SECTIONS) {
    for (const pid of sec.pages) {
      const pg = PAGE_BY_ID[pid];
      if (pg?.kind !== "docs") continue;
      const who = ownerOfPage(s, pid);
      for (const d of docsFor(pg.stepIds, s.answers, pg.id)) {
        const st = effectiveDoc(s, d.id).status;
        if (st === "pending") continue;
        missing.push({
          key: d.id,
          text: `${d.title}${who ? ` (${who.name})` : ""}: ${st === "rejected" ? "Sent back, upload a new file." : "Not uploaded yet."}`,
          step: d.stepId,
          page: pg.id,
          kind: "later",
        });
      }
    }
  }
  for (const d of signDocsFor("credit", s.answers)) {
    if (d.optional || isSigned(s, d.id, "credit")) continue;
    missing.push({
      key: `sign-${d.id}`,
      text: `${d.title}: Not signed yet.`,
      step: "submit",
      page: `sign-${d.id}`,
      kind: "later",
    });
  }
  const [signedN, signedTotal] = groupSignedCount(s, "credit");
  const signer = s.contacts.find((c) => c.role === "Credit signatory");
  const financeOwner = ownerOf(s, "finance");
  interface Row {
    key: string;
    title: string;
    owner: string;
    ownerRole: string;
    left: string;
    status: "Done" | "In progress" | "Not started";
    edit: () => void;
    /** Documents for this section, listed under it. */
    docs?: { id: string; title: string; note: string }[];
    /** Pages this row covers, to list what is left in it. */
    pages: string[];
  }
  const rows: Row[] = [
    {
      key: "team",
      title: "Your team",
      owner: persona.name,
      ownerRole: "Practice lead",
      left: s.contacts.length
        ? `${s.contacts.length} ${s.contacts.length === 1 ? "person" : "people"} added`
        : "No one added yet",
      status: s.contacts.length ? "Done" : "Not started",
      edit: () => go({ name: "wizard", page: "team" }),
      pages: ["team"],
    },
  ];
  for (const sec of ALL_SECTIONS) {
    const sum = ownerSummary(s, sec, persona.name);
    const { done, total } = progressOfPages(s, sec.pages);
    rows.push({
      key: sec.id,
      title: sec.title,
      owner: sum.name,
      ownerRole: sum.role,
      left: total === 0 ? "Nothing to answer" : `${done} of ${total} answered or sent`,
      status: stateOf(done, total),
      edit: () => go({ name: "wizard", page: sec.pages[0] }),
      pages: sec.pages,
      docs: sec.pages.flatMap((pid) => {
        const pg = PAGE_BY_ID[pid];
        if (pg?.kind !== "docs") return [];
        return docsFor(pg.stepIds, s.answers, pg.id).map((d) => {
          const doc = effectiveDoc(s, d.id);
          return {
            id: d.id,
            title: d.title,
            fileName: doc.status === "pending" ? doc.fileName : undefined,
            note:
              doc.status === "pending"
                ? (doc.fileName ?? "Uploaded")
                : doc.status === "rejected"
                  ? "Sent back"
                  : "Not uploaded yet",
          };
        });
      }),
    });
  }
  rows.push({
    key: "sign",
    title: "Credit agreements",
    owner: signer ? signer.name : persona.name,
    ownerRole: signer ? signer.role : "Practice lead",
    left:
      signedN >= signedTotal
        ? "All signed"
        : `${signedTotal - signedN} of ${signedTotal} to sign${
            financeOwner ? `. Prepared by ${financeOwner.name}` : ""
          }`,
    status: signedN >= signedTotal ? "Done" : signedN === 0 ? "Not started" : "In progress",
    edit: () => go({ name: "wizard", page: "sign-credit-app" }),
    pages: PAGES.filter((p) => p.kind === "sign" && p.signGroup !== "gpo").map((p) => p.id),
    docs: signDocsFor("credit", s.answers).map((d) => ({
      id: d.id,
      title: d.title,
      fileName: `${d.id}.pdf`,
      note: isSigned(s, d.id, "credit") ? "Signed" : "Ready to review",
    })),
  });
  // The GPO packet is signed by someone else, but the practice lead still reviews it here.
  const gpoDocs = signDocsFor("gpo", s.answers);
  if (gpoDocs.length) {
    const gpoSigner = s.contacts.find((c) => c.role === "GPO signatory");
    const [gN, gTotal] = groupSignedCount(s, "gpo");
    const gDone = gN >= gTotal;
    rows.push({
      key: "gpo",
      title: "GPO packet",
      owner: gpoSigner ? gpoSigner.name : persona.name,
      ownerRole: gpoSigner ? gpoSigner.role : "Practice lead",
      left: gDone
        ? "All signed"
        : s.scenarios.accountReady
          ? `${gTotal - gN} of ${gTotal} to sign`
          : "Waiting on your account number and HIN. The forms are filled in for you then.",
      status: gDone ? "Done" : gN > 0 ? "In progress" : "Not started",
      edit: () => go({ name: "wizard", page: "gpo-enroll" }),
      pages: ["gpo-enroll"],
      docs: gpoDocs.map((d) => ({
        id: d.id,
        title: d.title,
        fileName: `${d.id}.pdf`,
        note: isSigned(s, d.id, "gpo") ? "Signed" : "Ready to review",
      })),
    });
  }
  const open = rows.filter((r) => r.status !== "Done").length;
  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="stand" className="flex flex-col gap-3">
        <SectionTitle id="stand">Where things stand</SectionTitle>
        <p className="type-body-m text-mck-navy-80" role="status">
          {open === 0
            ? "Everything is done. You are ready to submit."
            : `${open} of ${rows.length} parts still open.`}
        </p>
        <ul className="border-border-default divide-border-default divide-y overflow-hidden rounded-2xl border bg-white">
          {rows.map((r) => (
            <ReviewRow
              key={r.key}
              row={r}
              left={[...blockers, ...missing]
                .filter((m) => r.pages.includes(m.page))
                .map((m) => m.text)}
            />
          ))}
        </ul>
      </section>

      <div className="flex flex-col gap-3">
        {tried > 0 && blockers.length > 0 && (
          <div ref={alertBox} tabIndex={-1} className="outline-none">
            <Alert
              type="error"
              title={`Fix ${blockers.length === 1 ? "this entry" : "these entries"} to submit`}
            >
              <ul className="mt-1 flex flex-col gap-1">
                {blockers.map((b) => (
                  <li key={b.key}>
                    <button
                      type="button"
                      onClick={() => go({ name: "wizard", page: b.page })}
                      className={cx("cursor-pointer text-left underline", FOCUS)}
                    >
                      {b.text}
                    </button>
                  </li>
                ))}
              </ul>
            </Alert>
          </div>
        )}
      </div>

      <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex flex-wrap items-center justify-between gap-3 border-t bg-white px-1 py-4">
        <Button variant="secondary" chevron="left" onClick={onBack}>
          Back
        </Button>
        <div className="flex flex-wrap justify-end gap-3">
          <Button
            onClick={() => {
              if (blockers.length) {
                setTried((n) => n + 1);
                return;
              }
              // Blank items are fine: McKesson starts now and the rest can be added later.
              submit(missing.length);
              setDone(true);
            }}
          >
            Submit to McKesson
          </Button>
        </div>
      </div>

      <Modal
        open={done}
        onClose={() => setDone(false)}
        title="Your onboarding is submitted."
        description={
          missing.length > 0
            ? `${missing.length} ${missing.length === 1 ? "item is" : "items are"} still open. Add ${missing.length === 1 ? "it" : "them"} any time from your status page.`
            : "Sit back while we review everything. We will tell you when it is time for next steps."
        }
        initialFocusRef={modalButton}
      >
        <Button
          ref={modalButton}
          fullWidth
          onClick={() => {
            setDone(false);
            go({ name: "status" });
          }}
        >
          Go to your status page
        </Button>
      </Modal>
    </div>
  );
}
