// The teammate view of "Onboarding": the same shell Dr. Patel has, with only what is assigned to
// this person in the left rail. There is no separate task list page.

import { useRef, useState, type ReactNode } from "react";
import { Alert, Button } from "@onboard/ui";
import { ASKS, CUSTOMER, PAGE_BY_ID, STEP_LABEL, signDocsFor } from "../data/journey";
import { PREP_SECTIONS, type PrepSection } from "../data/sections";
import { applicableSteps, effectiveDoc, isSigned, stepStatus, type CoreState } from "../derive";
import { usePlayground } from "../state";
import type { PortalRoute, RoleId, SignGroup, StepId } from "../types";
import {
  cx,
  FOCUS,
  LinkButton,
  PageHeading,
  Panel,
  StatusChip,
  Avatar,
  PageIntro,
} from "../ui/common";
import { OwnerBox } from "./OwnerBox";
import { ReviewRow, type ReviewRowData } from "./ReviewRow";
import { ownerOfPage, progressOfPages, stateOf } from "./owners";
import { SideRail, StepIcon, type RailItem } from "./SideRail";
import { Sign, SignedCopies } from "./Sign";
import { Choice, ChoiceGroup } from "../ui/Choice";
import { QuizFlow, Row } from "./Quiz";
import { askProblem } from "../ui/cards";
import { StepCards, asksFor, blockersIn, docsFor } from "./StepCards";

const WHY: Partial<Record<StepId, string>> = {
  situation: "A few quick answers about the practice.",
  controlled: "Early answers so nothing surprises you later.",
  business: "Confirm the business details we already have.",
  usage: "What you buy and how you order.",
  flags: "Any special ordering programs.",
  payment: "Who pays, how, and where invoices go.",
  locations: "Confirm where deliveries go.",
  license: "License and DEA details.",
  contacts: "Make sure we can reach you.",
  "financial-docs": "Upload the financial documents and a voided check or bank letter.",
  attestation: "A short letter confirming the license address.",
  "review-sign": "Read and sign the credit agreements.",
  "gpo-sign": "Sign the prefilled GPO forms.",
  "mfr-sign": "Review and sign the manufacturer forms that apply.",
  "mfr-email": "Some manufacturers email you separately.",
  signed: "Your signed copies.",
  status: "See how the review is going.",
};

const ROLE_CONTACT_NAME: Partial<Record<RoleId, string>> = {
  finance: "Finance",
  ops: "Business operations",
  regulatory: "Regulatory",
  credit: "Credit signatory",
  gpo: "GPO signatory",
  manufacturer: "Manufacturer signatory",
};

const SECTION_STEPS = new Set<StepId>(
  PREP_SECTIONS.flatMap((sec) => sec.pages.flatMap((p) => PAGE_BY_ID[p]?.stepIds ?? [])),
);

/** The sections the primary contact handed to this person, read from the real assignments. */
export function useMySections() {
  const { s, role } = usePlayground();
  const mine = s.contacts.find((c) => c.role === ROLE_CONTACT_NAME[role]);
  return PREP_SECTIONS.filter(
    (sec) => mine && sec.pages.some((pid) => ownerOfPage(s, pid)?.id === mine.id),
  );
}

export function sectionProgress(s: CoreState, sec: PrepSection) {
  return progressOfPages(s, sec.pages);
}

/** Items for this person that are not part of a section, such as signing. */
export function useMySteps(): StepId[] {
  const { s, role } = usePlayground();
  return applicableSteps(role, s).filter(
    (x) =>
      x !== "invitation" &&
      x !== "welcome" &&
      x !== "status" &&
      x !== "signed" &&
      x !== "mfr-email" &&
      !SECTION_STEPS.has(x),
  );
}

type Dest = { key: string; route: PortalRoute };

/** Where Back and Next go: this person's sections and tasks in rail order, then "My status". */
function useNeighbors(key: string): { prev?: PortalRoute; next: PortalRoute } {
  const sections = useMySections();
  const steps = useMySteps();
  const order: Dest[] = [
    ...sections.map<Dest>((x) => ({
      key: `sec-${x.id}`,
      route: { name: "section", id: x.id },
    })),
    ...steps.map<Dest>((st) => ({ key: `step-${st}`, route: { name: "task", step: st } })),
    ...(sections.length + steps.length > 0
      ? [{ key: "review", route: { name: "myreview" } } as Dest]
      : []),
  ];
  const i = order.findIndex((d) => d.key === key);
  return {
    prev: i > 0 ? order[i - 1].route : undefined,
    next: order[i + 1]?.route ?? { name: "team" },
  };
}

/** The same left rail Dr. Patel has, listing this person's own tasks. */
function TaskShell({ active, children }: { active: string; children: ReactNode }) {
  const { s, go, goStep, role } = usePlayground();
  const sections = useMySections();
  const steps = useMySteps();
  const items: RailItem[] = [
    ...sections.map<RailItem>((sec) => {
      const { done, total } = sectionProgress(s, sec);
      return {
        key: `sec-${sec.id}`,
        label: sec.title,
        state: stateOf(done, total),
        active: active === `sec-${sec.id}`,
        onSelect: () => go({ name: "section", id: sec.id }),
      };
    }),
    ...steps.map<RailItem>((st) => {
      const v = stepStatus(st, s);
      return {
        key: `step-${st}`,
        label: stepLabel(st),
        state: v === "Done" ? "Done" : v === "Not started" ? "Not started" : "In progress",
        active: active === `step-${st}`,
        onSelect: () => goStep(st),
      };
    }),
    ...(sections.length + steps.length > 0
      ? [
          {
            key: "review",
            label: "Review and submit",
            state: s.done[`review-${role}`] ? "Done" : "Not started",
            active: active === "review",
            onSelect: () => go({ name: "myreview" }),
          } as RailItem,
        ]
      : []),
  ];
  const here = items.find((i) => i.active) ?? items[0] ?? { label: undefined };
  return (
    <div className="grid gap-8 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <aside className="lg:self-start">
        <SideRail
          title="Onboarding"
          ariaLabel="Onboarding steps"
          mobileLabel={`Onboarding: ${here.label ?? "Nothing assigned yet"}`}
          items={items}
        />
      </aside>
      <div className="min-w-0 max-w-4xl">{children}</div>
    </div>
  );
}

/** The owner box for a teammate's own section or task. */
function MyOwnerBox({
  title,
  eyebrow,
  status,
  progress,
  children,
}: {
  title: string;
  eyebrow?: string;
  status: RailItem["state"];
  progress?: { done: number; total: number };
  children?: ReactNode;
}) {
  const { s, role, persona } = usePlayground();
  const mine = s.contacts.find((c) => c.role === ROLE_CONTACT_NAME[role]);
  return (
    <OwnerBox
      title={title}
      eyebrow={eyebrow}
      name={mine?.name ?? persona.name}
      role={mine?.role ?? persona.role}
      you
      status={status}
      progress={progress}
      avatarClass={persona.avatarClass}
    >
      {children}
    </OwnerBox>
  );
}

/** Landing for a teammate: straight into the first thing assigned to them. */
export function MyTasks() {
  const { persona } = usePlayground();
  const sections = useMySections();
  const steps = useMySteps();
  const first = persona.name.replace(/^Dr\.\s+/, "").split(" ")[0];
  if (sections.length > 0) return <SectionView id={sections[0].id} />;
  if (steps.length > 0) return <TaskDetail step={steps[0]} />;
  return (
    <TaskShell active="">
      <div className="flex flex-col gap-3">
        <PageHeading>Onboarding</PageHeading>
        <p className="type-body-l text-mck-navy-80">
          {`Hi ${first}. ${CUSTOMER.primaryName} has not assigned you anything yet. We will email you when something is ready.`}
        </p>
      </div>
    </TaskShell>
  );
}

export function SectionView({ id }: { id: string }) {
  const { s, go, role } = usePlayground();
  const sec = PREP_SECTIONS.find((x) => x.id === id);
  const [pi, setPi] = useState(0);
  const landAt = useRef<"first" | "last">("first");
  if (!sec) return null;
  const mine = s.contacts.find((c) => c.role === ROLE_CONTACT_NAME[role]);
  /** Only the parts of this category that are this person's. */
  const pages = sec.pages
    .filter((pid) => !mine || ownerOfPage(s, pid)?.id === mine.id)
    .map((p) => PAGE_BY_ID[p])
    .filter(Boolean);
  const page = pages[Math.min(pi, pages.length - 1)];
  if (!page) return null;
  const { done, total } = progressOfPages(s, [page.id]);
  const lastPage = pi >= pages.length - 1;
  const { prev, next } = useNeighbors(`sec-${sec.id}`);

  function toNext() {
    if (lastPage) go(next);
    else {
      landAt.current = "first";
      setPi(pi + 1);
    }
  }
  function toBack() {
    if (pi === 0) {
      if (prev) go(prev);
    } else {
      landAt.current = "last";
      setPi(pi - 1);
    }
  }
  const docs = page.kind === "docs" ? docsFor(page.stepIds, s.answers, page.id) : [];
  const sent = docs.filter((d) => effectiveDoc(s, d.id).status === "pending").length;

  return (
    <TaskShell active={`sec-${sec.id}`}>
      <div className="flex flex-col gap-6">
        <MyOwnerBox
          title={page.title}
          eyebrow={`Onboarding · ${sec.title}`}
          status={stateOf(done, total)}
          progress={page.kind === "docs" ? { done, total } : undefined}
        >
          {pages.length > 1 && (
            <nav aria-label="Parts in this section">
              <ol className="flex flex-wrap gap-x-2 gap-y-1">
                {pages.map((p, n) => (
                  <li key={p.id}>
                    <button
                      type="button"
                      aria-current={p.id === page.id ? "step" : undefined}
                      onClick={() => {
                        landAt.current = "first";
                        setPi(n);
                      }}
                      className={cx(
                        "type-body-s flex min-h-11 cursor-pointer items-center gap-2 rounded-full px-3",
                        p.id === page.id
                          ? "text-mck-blue-100 bg-[#f2f8fc] font-semibold"
                          : "text-content-muted hover:bg-[#f2f8fc]",
                        FOCUS,
                      )}
                    >
                      {p.title}
                    </button>
                  </li>
                ))}
              </ol>
            </nav>
          )}
        </MyOwnerBox>
        {page.kind === "asks" ? (
          <QuizFlow
            key={page.id}
            page={page}
            start={landAt.current}
            sectionTitle={page.title}
            headingLevel={2}
            onBackOut={toBack}
            onFinish={toNext}
            finishLabel="Next"
          />
        ) : (
          <>
            <div className="flex flex-col gap-3">
              <PageIntro>{page.intro}</PageIntro>
            </div>
            <section
              aria-label={`${page.title} documents`}
              className="border-border-default flex flex-col gap-4 rounded-3xl border p-4 sm:p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="type-body-s text-content-muted">
                  {sent} of {docs.length} sent
                </p>
                <StatusChip status={stateOf(sent, docs.length)} />
              </div>
              <StepCards asks={[]} docs={docs} showProblems={false} />
            </section>
            <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex items-center justify-between gap-3 border-t bg-white px-1 py-4">
              {pi > 0 || prev ? (
                <Button variant="secondary" chevron="left" onClick={toBack}>
                  Back
                </Button>
              ) : (
                <span />
              )}
              <Button chevron="right" onClick={toNext}>
                Next
              </Button>
            </div>
          </>
        )}
      </div>
    </TaskShell>
  );
}

const ROLE_CONTACT: Partial<Record<RoleId, string>> = {
  finance: "Finance",
  ops: "Business operations",
  regulatory: "Regulatory",
  credit: "Credit signatory",
  gpo: "GPO signatory",
  manufacturer: "Manufacturer signatory",
};

type FlowScreen = {
  key: string;
  heading: string;
  why?: string;
  /** Returns an error message to stop on this screen. Blank is never an error. */
  check?: () => string | undefined;
  onNext?: () => void;
  body: (error?: string) => ReactNode;
};

/** One question at a time, laid out exactly like Dr. Patel's questions. */
function StepFlow({
  intro,
  screens,
  onBackOut,
  onFinish,
}: {
  intro?: string;
  screens: FlowScreen[];
  onBackOut: () => void;
  onFinish: () => void;
}) {
  const [idx, setIdx] = useState(0);
  const [error, setError] = useState<string>();
  const sc = screens[idx];
  const last = idx >= screens.length - 1;
  return (
    <div className="flex flex-col gap-6">
      {intro && <PageIntro>{intro}</PageIntro>}
      <div className="flex flex-col gap-3">
        <p className="type-body-s text-content-muted font-semibold" role="status">
          {screens.length > 1 ? `Question ${idx + 1} of ${screens.length}` : "One question"}
        </p>
        <PageHeading level={2}>{sc.heading}</PageHeading>
      </div>
      {sc.body(error)}
      {sc.why && (
        <p className="type-body-s text-content-muted max-w-xl">
          <span className="font-semibold">Why we ask: </span>
          {sc.why}
        </p>
      )}
      <Row
        back={() => {
          setError(undefined);
          if (idx === 0) onBackOut();
          else setIdx(idx - 1);
        }}
        next={() => {
          const e = sc.check?.();
          if (e) {
            setError(e);
            return;
          }
          setError(undefined);
          sc.onNext?.();
          if (last) onFinish();
          else setIdx(idx + 1);
        }}
        nextLabel="Next"
      />
    </div>
  );
}

function OwnContact({ onBackOut, onFinish }: { onBackOut: () => void; onFinish: () => void }) {
  const { s, role, persona } = usePlayground();
  const mine = s.contacts.find((c) => c.role === ROLE_CONTACT[role]);
  const [right, setRight] = useState<string | null>(null);
  return (
    <StepFlow
      onBackOut={onBackOut}
      onFinish={onFinish}
      screens={[
        {
          key: "own",
          heading: "Are these your details?",
          why: "McKesson uses them to reach you about this account.",
          body: () => (
            <div className="flex max-w-xl flex-col gap-4">
              {role === "credit" && (
                <Alert type="success" title="You are named as a credit signatory">
                  {CUSTOMER.primaryName} named you early, so the credit agreements will reach you
                  when they are ready.
                </Alert>
              )}
              <Panel className="flex flex-col gap-3">
                <div className="flex items-center gap-3">
                  <Avatar initials={persona.initials} className={persona.avatarClass} />
                  <div>
                    <p className="type-body-l text-content-brand font-semibold">
                      {mine?.name ?? persona.name}
                    </p>
                    <p className="type-body-s text-content-muted">{mine?.role}</p>
                  </div>
                </div>
                <p className="type-body-m text-mck-navy-80">
                  {mine?.email} · {mine?.phone}
                </p>
                <p className="type-body-s text-mck-navy-80">
                  <span className="font-semibold">Assigned to you: </span>
                  {mine?.tasks.length ? mine.tasks.join(", ") : "Nothing yet. Stay reachable."}
                </p>
              </Panel>
              <ChoiceGroup
                name="own-contact"
                legend="Are these details right?"
                hideLegend
                value={right}
                onChange={setRight}
              >
                <Choice value="yes" title="Yes, these are right" />
                <Choice value="no" title="No, something is off" />
              </ChoiceGroup>
              {right === "no" && (
                <Alert type="info">
                  Tell {CUSTOMER.primaryName} and they will fix it from Team status.
                </Alert>
              )}
            </div>
          ),
        },
      ]}
    />
  );
}

const SELF = "self";
const REMIND = "remind";

function MfrEmail() {
  const { markDone, markUndone, s } = usePlayground();
  const choice = s.done["mfr-email-remind"] ? REMIND : s.done["mfr-email"] ? SELF : null;
  return (
    <div className="flex flex-col gap-4">
      <Alert type="info" title="This one happens outside the portal">
        Some manufacturers send their own email. Answer it directly with them. McKesson and your GPO
        cannot answer manufacturer form questions for you.
      </Alert>
      <Panel tone="subtle" className="flex flex-col gap-2">
        <p className="type-eyebrow-s text-content-muted">What it might look like</p>
        <p className="type-body-m text-content-brand font-semibold">
          From: Example Pharma A · Subject: Please confirm your program enrollment
        </p>
        <p className="type-body-m text-mck-navy-80">
          A short form and a few questions only you can answer.
        </p>
      </Panel>
      <ChoiceGroup
        name="mfr-email"
        legend="How would you like to handle it?"
        value={choice}
        onChange={(v) => {
          markDone("mfr-email");
          if (v === REMIND) markDone("mfr-email-remind");
          else markUndone("mfr-email-remind");
        }}
      >
        <Choice value={SELF} title="I will reply when it arrives" />
        <Choice value={REMIND} title="Remind me in a few days" />
      </ChoiceGroup>
      <p role="status" className="type-body-m text-content-brand min-h-6">
        {choice === SELF && "Noted. We will not chase you for this one."}
        {choice === REMIND && "Got it. We will remind you in 3 days."}
      </p>
    </div>
  );
}

/** The rail names credit signing the same way Dr. Patel's rail does. */
const stepLabel = (st: StepId) => (st === "review-sign" ? "Credit application" : STEP_LABEL[st]);

const SIGN_GROUP: Partial<Record<StepId, SignGroup>> = {
  "review-sign": "credit",
  "gpo-sign": "gpo",
  "mfr-sign": "mfr",
};

/** Signing in the rail: each form is a part of the step, read in full, then signed. */
function SignStep({
  group,
  prev,
  next,
  startAtEmail,
}: {
  group: SignGroup;
  prev?: PortalRoute;
  next: PortalRoute;
  /** Open on the manufacturer-email part (from a notification). */
  startAtEmail?: boolean;
}) {
  const { s, go } = usePlayground();
  const docs = signDocsFor(group, s.answers);
  // Manufacturer emails are one more part of this step, not a rail item of their own.
  const parts = [
    ...docs.map((d) => ({
      id: d.id,
      title: d.title,
      done: isSigned(s, d.id, group),
      doc: true,
      optional: d.optional,
    })),
    ...(group === "mfr"
      ? [
          {
            id: "mfr-email",
            title: "Separate manufacturer emails",
            done: Boolean(s.done["mfr-email"]),
            doc: false,
            optional: false,
          },
        ]
      : []),
  ];
  const [i, setI] = useState(() =>
    startAtEmail
      ? Math.max(0, parts.length - 1)
      : Math.max(
          0,
          parts.findIndex((p) => p.doc && !p.done && !p.optional),
        ),
  );
  const at = Math.min(i, Math.max(parts.length - 1, 0));
  const part = parts[at];
  const waiting = group === "gpo" && !s.scenarios.accountReady;
  if (!part && !waiting) return null;
  const last = at >= parts.length - 1;
  return (
    <div className="flex flex-col gap-6">
      {!waiting && parts.length > 1 && (
        <nav aria-label="Parts in this step">
          <ol className="flex flex-wrap gap-x-2 gap-y-1">
            {parts.map((p, n) => (
              <li key={p.id}>
                <button
                  type="button"
                  aria-current={n === at ? "step" : undefined}
                  onClick={() => setI(n)}
                  className={cx(
                    "type-body-s flex min-h-11 cursor-pointer items-center gap-2 rounded-full px-3",
                    n === at
                      ? "text-mck-blue-100 bg-[#f2f8fc] font-semibold"
                      : "text-content-muted hover:bg-[#f2f8fc]",
                    FOCUS,
                  )}
                >
                  <StepIcon
                    state={p.done ? "Done" : n === at ? "In progress" : "Not started"}
                    active={n === at && !p.done}
                    size={16}
                  />
                  {p.title}
                  <span className="sr-only">
                    {p.done ? (p.doc ? " (signed)" : " (done)") : p.doc ? " (not signed)" : ""}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
      )}
      {part && !part.doc ? (
        <MfrEmail />
      ) : (
        <Sign key={part?.id ?? "waiting"} group={group} docId={part?.id} embedded />
      )}
      <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex items-center justify-between gap-3 border-t bg-white px-1 py-4">
        {at > 0 || prev ? (
          <Button
            variant="secondary"
            chevron="left"
            onClick={() => (at > 0 ? setI(at - 1) : prev && go(prev))}
          >
            Back
          </Button>
        ) : (
          <span />
        )}
        <Button chevron="right" onClick={() => (last || waiting ? go(next) : setI(at + 1))}>
          Next
        </Button>
      </div>
    </div>
  );
}

export function TaskDetail({ step }: { step: StepId }) {
  const { s, go } = usePlayground();
  const railKey = step === "mfr-email" ? "mfr-sign" : step;
  const { prev, next } = useNeighbors(`step-${railKey}`);
  const [show, setShow] = useState(false);
  const asks = asksFor([step], s.answers);
  const docs = docsFor([step], s.answers);
  const generic = asks.length + docs.length > 0;
  const quiz = asks.length > 0 && docs.length === 0;
  const flow = step === "contacts";
  const backOut = () => prev && go(prev);
  const finish = () => go(next);
  const signGroup = SIGN_GROUP[step] ?? (step === "mfr-email" ? "mfr" : undefined);
  const blockers = blockersIn(asks, s.answers);

  const v = stepStatus(step, s);
  return (
    <TaskShell active={`step-${railKey}`}>
      <div className="flex flex-col gap-6">
        <MyOwnerBox
          title={stepLabel(railKey)}
          eyebrow="Onboarding"
          status={v === "Done" ? "Done" : v === "Not started" ? "Not started" : "In progress"}
        />
        {!quiz && !flow && (
          <div className="flex flex-col gap-3">
            <p className="type-body-l text-mck-navy-80">{WHY[step]}</p>
          </div>
        )}

        {signGroup && (
          <SignStep group={signGroup} prev={prev} next={next} startAtEmail={step === "mfr-email"} />
        )}
        {quiz ? (
          <QuizFlow
            key={step}
            anyPage
            page={{
              id: `step-${step}`,
              step: 0,
              title: STEP_LABEL[step],
              intro: WHY[step] ?? "",
              kind: "asks",
              stepIds: [step],
            }}
            start="first"
            sectionTitle={STEP_LABEL[step]}
            headingLevel={2}
            onBackOut={() => prev && go(prev)}
            onFinish={() => go(next)}
          />
        ) : (
          generic && <StepCards asks={asks} docs={docs} showProblems={show} />
        )}
        {step === "contacts" && <OwnContact onBackOut={backOut} onFinish={finish} />}
        {step === "signed" && <SignedCopies group="credit" />}

        {!quiz && !signGroup && !flow && (
          <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex items-center justify-between gap-3 border-t bg-white px-1 py-4">
            {prev ? (
              <Button variant="secondary" chevron="left" onClick={() => go(prev)}>
                Back
              </Button>
            ) : (
              <span />
            )}
            <div className="flex items-center gap-3">
              {show && blockers.length > 0 && (
                <LinkButton onClick={() => setShow(false)}>Hide problems</LinkButton>
              )}
              <Button
                chevron="right"
                onClick={() => {
                  if (generic && blockers.length) setShow(true);
                  else go(next);
                }}
              >
                Next
              </Button>
            </div>
          </div>
        )}
      </div>
    </TaskShell>
  );
}

/** A teammate's last step: look over their own work, then send it back to Dr. Patel. */
export function MyReview() {
  const { s, go, role, markDone, persona } = usePlayground();
  const sections = useMySections();
  const steps = useMySteps();
  const { prev } = useNeighbors("review");
  const [tried, setTried] = useState(false);
  const sent = Boolean(s.done[`review-${role}`]);

  const rows = sections.map((sec) => {
    const { done, total } = sectionProgress(s, sec);
    const mine = sec.pages.filter((pid) => ownerOfPage(s, pid));
    const wrong: string[] = [];
    const open: string[] = [];
    for (const a of ASKS) {
      if (!sec.pages.includes(a.page) || (a.showIf && !a.showIf(s.answers))) continue;
      const p = askProblem(a, s.answers[a.id]);
      if (!p) continue;
      (p.soft ? open : wrong).push(`${a.label}: ${p.message}`);
    }
    for (const pid of sec.pages) {
      const pg = PAGE_BY_ID[pid];
      if (pg?.kind !== "docs") continue;
      for (const d of docsFor(pg.stepIds, s.answers, pg.id)) {
        if (effectiveDoc(s, d.id).status !== "pending") open.push(`${d.title}: Not uploaded yet.`);
      }
    }
    void mine;
    return {
      row: {
        key: sec.id,
        title: sec.title,
        owner: persona.name,
        ownerRole: "You",
        left: total === 0 ? "Nothing to answer" : `${done} of ${total} answered or sent`,
        status: stateOf(done, total),
        edit: () => go({ name: "section", id: sec.id }),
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
      } as ReviewRowData,
      wrong,
      open,
    };
  });
  const stepRows = steps.map((st) => {
    const v = stepStatus(st, s);
    return {
      row: {
        key: `step-${st}`,
        title: stepLabel(st),
        owner: persona.name,
        ownerRole: "You",
        left:
          v === "Done" ? "Finished." : v === "Not started" ? "Not started yet." : "In progress.",
        status: v === "Done" ? "Done" : v === "Not started" ? "Not started" : "In progress",
        edit: () => go({ name: "task", step: st }),
      } as ReviewRowData,
      wrong: [] as string[],
      open: [] as string[],
    };
  });
  const all = [...rows, ...stepRows];
  const wrong = all.flatMap((r) => r.wrong);
  const openCount = all.filter((r) => r.row.status !== "Done").length;

  return (
    <TaskShell active="review">
      <div className="flex flex-col gap-6">
        <MyOwnerBox
          title="Review and submit"
          eyebrow="Onboarding"
          status={sent ? "Done" : "In progress"}
        />
        <PageIntro>
          Look over what you did before you send it to {CUSTOMER.primaryName}. Open a part to see
          the details or change something.
        </PageIntro>
        <p className="type-body-m text-mck-navy-80" role="status">
          {openCount === 0
            ? "Everything is done. You are ready to submit."
            : `${openCount} of ${all.length} parts still open. You can still submit.`}
        </p>
        <ul className="border-border-default divide-border-default divide-y overflow-hidden rounded-2xl border bg-white">
          {all.map((r) => (
            <ReviewRow key={r.row.key} row={r.row} left={[...r.wrong, ...r.open]} />
          ))}
        </ul>
        {steps.map((st) => {
          const g = SIGN_GROUP[st];
          return g ? <SignedCopies key={g} group={g} /> : null;
        })}
        {tried && wrong.length > 0 && (
          <Alert
            type="error"
            title={`Fix ${wrong.length === 1 ? "this entry" : "these entries"} to submit`}
          >
            <ul className="mt-1 flex list-disc flex-col gap-1 pl-5">
              {wrong.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </Alert>
        )}
        {sent && (
          <Alert type="success" title="Sent">
            {CUSTOMER.primaryName} can see your work. You can still come back and change something.
          </Alert>
        )}
        <div className="border-border-default sticky bottom-0 z-20 -mx-1 flex items-center justify-between gap-3 border-t bg-white px-1 py-4">
          {prev ? (
            <Button variant="secondary" chevron="left" onClick={() => go(prev)}>
              Back
            </Button>
          ) : (
            <span />
          )}
          <Button
            onClick={() => {
              if (wrong.length) {
                setTried(true);
                return;
              }
              markDone(`review-${role}`);
              go({ name: "team" });
            }}
          >
            Submit to {CUSTOMER.primaryName}
          </Button>
        </div>
      </div>
    </TaskShell>
  );
}
