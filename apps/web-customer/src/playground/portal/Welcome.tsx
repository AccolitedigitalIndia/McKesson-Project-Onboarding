// Welcome, with "How to prepare" inline. The playground opens on Welcome.
import { greetName } from "./owners";

import { CUSTOMER } from "../data/journey";
import { PATEL_NEEDS, PREP_SECTIONS } from "../data/sections";
import { useMySections } from "./Tasks";
import { usePlayground } from "../state";
import { Button } from "@onboard/ui";
import { useState, type ReactNode } from "react";
import type { RoleId } from "../types";
import {
  Avatar,
  CalendarGlyph,
  ChatGlyph,
  ClockGlyph,
  cx,
  DocGlyph,
  FOCUS,
  MailGlyph,
  PhoneGlyph,
  UploadGlyph,
} from "../ui/common";
import { PAGE_BY_ID } from "../data/journey";

const CARD_BORDER = "border-[0.5px] border-[#b6e2fa]";
const CARD =
  "rounded-2xl border border-[#d6e8f3] bg-white shadow-[0_1px_2px_rgba(20,51,89,0.06),0_6px_20px_rgba(20,51,89,0.06)]";
const NAVY_GRADIENT = "bg-[linear-gradient(130deg,#1d3257_0%,#005a8c_100%)]";

/** Section heading from the Artemis design: title with an orange bar, description on the right. */
function SectionHead({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between lg:gap-14">
      <div className="flex shrink-0 flex-col gap-2.5">
        <h2 id={id} className="text-mck-navy-100 text-2xl font-semibold leading-tight sm:text-3xl">
          {title}
        </h2>
      </div>
      <p className="max-w-xl text-base leading-relaxed text-[#4b3a5a] sm:text-lg">{children}</p>
    </div>
  );
}

function IconTile({ children }: { children: ReactNode }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "flex size-16 shrink-0 items-center justify-center rounded-xl text-[#b6e2fa]",
        NAVY_GRADIENT,
      )}
    >
      {children}
    </span>
  );
}

function StatCard({
  icon,
  big,
  title,
  children,
}: {
  icon: ReactNode;
  big: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <div className={cx(CARD, "flex h-full flex-col gap-4 p-6")}>
      <span
        aria-hidden="true"
        className={cx(
          "flex size-12 items-center justify-center rounded-xl text-[#b6e2fa]",
          NAVY_GRADIENT,
        )}
      >
        {icon}
      </span>
      <div className="flex flex-col gap-1">
        <p className="text-mck-navy-100 text-3xl font-semibold leading-tight">{big}</p>
        <p className="text-mck-navy-100 text-base font-semibold">{title}</p>
      </div>
      <div className="flex flex-col gap-3 text-sm leading-[21px] text-[#4b3a5a]">{children}</div>
    </div>
  );
}

const iconLink =
  "text-mck-navy-100 hover:bg-surface-subtle flex size-11 shrink-0 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-mck-navy-100";

function TeamMember({
  name,
  role,
  initials,
  phone,
  email,
}: {
  name: string;
  role: string;
  initials: string;
  phone: string;
  email: string;
}) {
  return (
    <li className="flex min-w-0 items-center gap-3 py-3 first:pt-0 last:pb-0">
      <Avatar initials={initials} size={36} className="bg-mck-navy-100 text-sm text-white" />
      <p className="min-w-0 flex-1 text-sm leading-tight text-[#4b3a5a]">
        <span className="text-mck-navy-100 block font-semibold">{name}</span>
        {role}
      </p>
      <a
        href={`tel:${phone.replace(/\D/g, "")}`}
        aria-label={`Call ${name}, ${phone}`}
        title={phone}
        className={iconLink}
      >
        <PhoneGlyph size={18} />
      </a>
      <a
        href={`mailto:${email}`}
        aria-label={`Email ${name}, ${email}`}
        title={email}
        className={iconLink}
      >
        <MailGlyph size={18} />
      </a>
    </li>
  );
}

function SupportContacts() {
  return (
    <ul className="divide-border-default flex flex-col divide-y">
      <TeamMember
        name={CUSTOMER.sales.name}
        role={CUSTOMER.sales.role}
        initials="MD"
        phone={CUSTOMER.sales.phone}
        email={CUSTOMER.sales.email}
      />
      <TeamMember
        name={CUSTOMER.specialist.name}
        role={CUSTOMER.specialist.role}
        initials="TR"
        phone={CUSTOMER.specialist.phone}
        email={CUSTOMER.specialist.email}
      />
    </ul>
  );
}

/** Replaces the old navy team card in the hero. */
function WhatYouWillDo({ items }: { items: string[] }) {
  return (
    <section aria-labelledby="role-do" className={cx(CARD, "flex flex-col gap-4 bg-white p-6")}>
      <h2 id="role-do" className="text-mck-navy-100 text-[22px] font-semibold leading-[29px]">
        What you will do
      </h2>
      <ul className="text-mck-navy-100 list-disc pl-5 text-base leading-6">
        {items.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </section>
  );
}

/** The pale-blue hero: welcome text, team card and the three "what to expect" cards. */
function Hero({
  eyebrow,
  title,
  intro,
  cta,
  items,
  showStats = true,
}: {
  items: string[];
  /** The three "time, review, support" cards. Only the practice lead sees them. */
  showStats?: boolean;
  eyebrow?: string;
  title: string;
  intro: string;
  cta: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-6">
      <section className="rounded-3xl bg-[#ecf5f8] p-6 sm:p-8 lg:p-10">
        <div className="grid items-center gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
          <div className="flex flex-col gap-4">
            {eyebrow && <p className="type-eyebrow-s text-content-muted">{eyebrow}</p>}
            <h1 className="text-mck-navy-100 text-3xl font-semibold leading-tight sm:text-4xl lg:text-[44px] lg:leading-[1.15]">
              {title}
            </h1>
            <p className="max-w-prose text-lg leading-relaxed text-[#333]">{intro}</p>
            <div className="mt-2 flex flex-wrap gap-3">{cta}</div>
          </div>
          <WhatYouWillDo items={items} />
        </div>
      </section>
      {showStats && (
        <div className="grid gap-5 md:grid-cols-3">
          <StatCard icon={<ClockGlyph size={28} />} big="35 minutes" title="Your time to complete">
            Complete onboarding at your own pace. We save your progress as you go.
          </StatCard>
          <StatCard
            icon={<CalendarGlyph size={28} />}
            big="7 to 10 days"
            title="McKesson review time"
          >
            Includes account setup and the credit and regulatory reviews. You always see who we are
            waiting on.
          </StatCard>
          <StatCard icon={<ChatGlyph size={28} />} big="24/7 support" title="Get in touch">
            Call, message or email your McKesson team whenever you need an answer.
            <SupportContacts />
          </StatCard>
        </div>
      )}
    </div>
  );
}

/** The pill from the design: one clear next step. */
function StartBar({ label, text, onClick }: { label: string; text: string; onClick: () => void }) {
  return (
    <div
      className={cx(
        "sticky bottom-3 z-10 flex items-center justify-between gap-3 rounded-[44px] border border-[#b6e2fa]/80 p-2 sm:bottom-4 sm:p-4 sm:pl-8",
        "bg-[linear-gradient(175deg,rgba(29,50,87,0.95)_0%,rgba(0,90,140,0.95)_100%)] text-white",
      )}
    >
      <p className="hidden text-base leading-6 sm:block">
        <span className="font-semibold">Let&rsquo;s get started. </span>
        <span>{text}</span>
      </p>
      <button
        type="button"
        onClick={onClick}
        className={cx(
          "text-mck-navy-100 min-h-11 w-full shrink-0 cursor-pointer rounded-full bg-[#ffc98a] px-7 py-3 text-sm font-medium hover:bg-[#ffd9aa] sm:w-auto",
          FOCUS,
        )}
      >
        {label}
      </button>
    </div>
  );
}

interface HowStep {
  title: string;
  body: string;
  who: string;
}

const TRACK: HowStep = {
  title: "Track progress",
  body: "McKesson reviews credit and regulatory items. You always see who we are waiting on.",
  who: "McKesson",
};
const OPEN_TASKS: HowStep = {
  title: "Open your tasks",
  body: "You see only the parts Dr. Patel handed to you, nothing else.",
  who: "You",
};

/** What actually happens, per role. Dr. Patel hands work off; everyone else does their own part. */
const HOW_BY_ROLE: Record<RoleId, HowStep[]> = {
  primary: [
    {
      title: "Add your team",
      body: "Add the people who will help. Skip this to handle everything yourself.",
      who: "You",
    },
    {
      title: "Hand off sections",
      body: "Choose who handles business details, ordering, payment and licensing. You can take a section back any time.",
      who: "You",
    },
    {
      title: "Review and submit",
      body: "Confirm what we already know, see what each person has finished and what is left, then submit.",
      who: "You and your team",
    },
    TRACK,
  ],
  finance: [
    OPEN_TASKS,
    {
      title: "Add payment details",
      body: "Confirm the accounts payable contact and payment method.",
      who: "You",
    },
    {
      title: "Upload financial documents",
      body: "Financial statements, aging summary and a voided check or bank letter.",
      who: "You",
    },
    TRACK,
  ],
  ops: [
    OPEN_TASKS,
    {
      title: "Confirm locations",
      body: "Check the ship-to address and who receives deliveries.",
      who: "You",
    },
    {
      title: "Tell us how you order",
      body: "A rough monthly purchase estimate and how you place orders.",
      who: "You",
    },
    TRACK,
  ],
  regulatory: [
    OPEN_TASKS,
    {
      title: "Provide licenses",
      body: "Upload licenses only if we cannot verify them ourselves.",
      who: "You",
    },
    {
      title: "Controlled substances",
      body: "Answer the controlled substance questions and sign the attestation if asked.",
      who: "You",
    },
    TRACK,
  ],
  credit: [
    {
      title: "Wait for the agreements",
      body: "Finance prepares the credit application from the payment details. You do not fill it in.",
      who: "Your finance contact",
    },
    {
      title: "Review each agreement",
      body: "Credit application, terms of sale and ACH authorization. Read each one in full.",
      who: "You",
    },
    {
      title: "Sign",
      body: "Sign each agreement. The personal guarantee is optional.",
      who: "You",
    },
    TRACK,
  ],
  gpo: [
    OPEN_TASKS,
    {
      title: "Wait for the account number",
      body: "We open the GPO packet once McKesson has issued the account number and HIN.",
      who: "McKesson",
    },
    {
      title: "Sign the GPO packet",
      body: "Review and sign the short GPO packet.",
      who: "You",
    },
    TRACK,
  ],
  manufacturer: [
    OPEN_TASKS,
    {
      title: "Review the forms",
      body: "We only show the manufacturer forms that apply to this practice.",
      who: "You",
    },
    {
      title: "Complete and sign",
      body: "Fill in each form correctly and sign.",
      who: "You",
    },
    TRACK,
  ],
};

const HOW_ICONS = [DocGlyph, UploadGlyph, DocGlyph, ClockGlyph];

function HowItWorks() {
  const { role } = usePlayground();
  const steps = HOW_BY_ROLE[role];
  return (
    <section aria-labelledby="how-title" className="flex flex-col gap-8">
      <SectionHead id="how-title" title="How it works">
        {role === "primary"
          ? "You set up who helps, each person completes their part, and you submit when everything is done."
          : "You only do your part. Dr. Patel and McKesson handle the rest."}
      </SectionHead>
      <ol className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {steps.map((st, i) => {
          const Icon = HOW_ICONS[i];
          return (
            <li
              key={st.title}
              className="flex h-full flex-col gap-5 rounded-2xl bg-[#143359] p-6 text-white shadow-[0_6px_20px_rgba(20,51,89,0.18)]"
            >
              <div className="flex items-start justify-between">
                <IconTile>
                  <Icon size={26} />
                </IconTile>
                <span className="rounded-2xl bg-[#ecf5f8] px-2.5 py-1.5 text-[10px] font-semibold uppercase leading-none tracking-[1.4px] text-[#007bc7]">
                  Step {i + 1}
                </span>
              </div>
              <div className="flex flex-1 flex-col gap-2">
                <p className="text-xl font-semibold leading-snug">{st.title}</p>
                <p className="text-sm font-medium leading-6 text-[#ecf5f8]">{st.body}</p>
              </div>
              <p className="text-sm font-medium opacity-70">Done by: {st.who}</p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function HowToPrepare() {
  const { role } = usePlayground();
  const mine = useMySections();
  const list = role === "primary" ? PREP_SECTIONS : mine;
  /** Sections grouped by the team that usually handles them: one group open at a time. */
  const groups = [...new Set(list.map((x) => x.role))].map((dept) => ({
    dept,
    sections: list.filter((x) => x.role === dept),
  }));
  const [open, setOpen] = useState<string | null>(groups[0]?.dept ?? null);
  if (list.length === 0) return null;
  return (
    <section aria-labelledby="prepare-title" className="flex flex-col gap-8">
      <SectionHead
        id="prepare-title"
        title={role === "primary" ? "How to prepare" : "What to have ready"}
      >
        Here is what each part of onboarding needs. When you start, you will choose who handles each
        part.
      </SectionHead>
      <div className="flex flex-col gap-3">
        {groups.map((g) => {
          const on = open === g.dept;
          const panelId = `prep-${g.dept.replace(/\W+/g, "-")}`;
          return (
            <div key={g.dept} className={cx(CARD, "overflow-hidden")}>
              <h3>
                <button
                  type="button"
                  aria-expanded={on}
                  aria-controls={panelId}
                  onClick={() => setOpen(on ? null : g.dept)}
                  className={cx(
                    "flex min-h-16 w-full cursor-pointer items-center justify-between gap-4 p-5 text-left sm:px-6",
                    FOCUS,
                  )}
                >
                  <span className="flex flex-col gap-1">
                    <span className="text-mck-navy-100 text-xl font-semibold leading-snug">
                      {g.dept}
                    </span>
                    <span className="text-sm text-[#4b3a5a]">
                      {g.sections.map((x) => x.title).join(", ")}
                    </span>
                  </span>
                  <span aria-hidden="true" className="text-mck-navy-100 text-2xl leading-none">
                    {on ? "\u2212" : "+"}
                  </span>
                </button>
              </h3>
              <div
                id={panelId}
                hidden={!on}
                className="border-t border-[#e3eef6] px-5 py-5 sm:px-6"
              >
                <div
                  className={cx(
                    "grid gap-6",
                    g.sections.length >= 3 ? "lg:grid-cols-3" : "lg:grid-cols-2",
                  )}
                >
                  {g.sections.map((sec) => (
                    <div key={sec.id} className="flex flex-col gap-3">
                      <h4 className="text-mck-navy-100 text-lg font-semibold">{sec.title}</h4>
                      <ul className="flex flex-col gap-3">
                        {(role === "primary" ? (PATEL_NEEDS[sec.id] ?? sec.needs) : sec.needs).map(
                          (n) => (
                            <li
                              key={n.text}
                              className="flex gap-3 text-sm leading-[21px] text-[#333]"
                            >
                              <span
                                aria-hidden="true"
                                className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-[#e6f6f3] text-[#0b7a69]"
                              >
                                <svg
                                  viewBox="0 0 24 24"
                                  className="size-3"
                                  fill="none"
                                  stroke="currentColor"
                                  strokeWidth="3"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                >
                                  <path d="M5 12l5 5 9-10" />
                                </svg>
                              </span>
                              <span>
                                {n.text}
                                {n.depends && (
                                  <span className="block text-[#6b5a7a]">{n.depends}.</span>
                                )}
                              </span>
                            </li>
                          ),
                        )}
                      </ul>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

const NEXT_STEPS = [
  { title: "Account setup", body: "Pricing and supplier agreement", time: "1-2 business days" },
  { title: "Credit review", body: "Financial verification", time: "2-3 business days" },
  { title: "Regulatory review", body: "License and regulatory review", time: "3-5 business days" },
  { title: "Ordering setup", body: "Technology and ordering access", time: "1 business day" },
];

const ROW = 148;
const FLOW_H = ROW * NEXT_STEPS.length;
const FLOW_L = 15;
const FLOW_R = 85;
const FLOW_CARD_L = 30;
const FLOW_CARD_R = 70;
const flowY = (i: number) => ROW * i + ROW / 2;
const FLOW_IN = NEXT_STEPS.map(
  (_, i) =>
    `M ${FLOW_L} ${FLOW_H / 2} C ${(FLOW_L + FLOW_CARD_L) / 2} ${FLOW_H / 2} ${(FLOW_L + FLOW_CARD_L) / 2} ${flowY(i)} ${FLOW_CARD_L} ${flowY(i)}`,
);
const FLOW_OUT = NEXT_STEPS.map(
  (_, i) =>
    `M ${FLOW_CARD_R} ${flowY(i)} C ${(FLOW_CARD_R + FLOW_R) / 2} ${flowY(i)} ${(FLOW_CARD_R + FLOW_R) / 2} ${FLOW_H / 2} ${FLOW_R} ${FLOW_H / 2}`,
);

function StepCard({ st }: { st: (typeof NEXT_STEPS)[number] }) {
  return (
    <div className={cx("flex flex-col gap-2 rounded-2xl bg-white px-5 py-4", CARD_BORDER)}>
      <p className="text-base font-semibold leading-6 text-black">{st.title}</p>
      <p className="text-sm leading-[21px] text-[#4a5565]">{st.body}</p>
      <p className="text-mck-navy-100 flex w-fit items-center gap-2 rounded-full bg-[#e1f1fb] px-3 py-1 text-sm leading-[21px]">
        <CalendarGlyph size={16} />
        {st.time}
      </p>
    </div>
  );
}

function Pin({ children }: { children: string }) {
  return (
    <span className="bg-mck-navy-100 mx-auto w-fit rounded-full px-5 py-2 text-sm font-semibold text-white">
      {children}
    </span>
  );
}

function WhatsNext() {
  return (
    <section aria-labelledby="next" className="flex flex-col gap-8">
      <div className="flex flex-col gap-3">
        <h2
          id="next"
          className="text-mck-navy-100 text-2xl font-semibold leading-tight sm:text-3xl"
        >
          Here&rsquo;s what happens next
        </h2>
        <p className="max-w-2xl text-base leading-relaxed text-[#4b3a5a] sm:text-lg">
          Once you submit, these reviews overlap, so you may see progress on several at once. Most
          approvals finish within 7 to 10 business days.
        </p>
      </div>
      <div className={cx("flex flex-col gap-4 rounded-3xl bg-[#ecf5f8] p-5 sm:p-8", CARD_BORDER)}>
        <div className="lg:hidden">
          <Pin>You submit</Pin>
        </div>

        <ul className="flex flex-col gap-3 lg:hidden">
          {NEXT_STEPS.map((st) => (
            <li key={st.title}>
              <StepCard st={st} />
            </li>
          ))}
        </ul>

        <div className="relative hidden lg:block" style={{ height: FLOW_H }}>
          <svg
            aria-hidden="true"
            viewBox={`0 0 100 ${FLOW_H}`}
            preserveAspectRatio="none"
            className="absolute inset-0 size-full overflow-visible"
          >
            {[...FLOW_IN, ...FLOW_OUT].map((p) => (
              <path
                key={p}
                d={p}
                fill="none"
                stroke="#7db8dc"
                strokeWidth="3"
                strokeDasharray="2 8"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
          <span
            className="bg-mck-navy-100 absolute w-32 -translate-x-1/2 -translate-y-1/2 rounded-2xl px-3 py-3 text-center text-sm font-semibold text-white"
            style={{ left: `${FLOW_L}%`, top: FLOW_H / 2 }}
          >
            You submit
          </span>
          <span
            className="bg-mck-navy-100 absolute w-32 -translate-x-1/2 -translate-y-1/2 rounded-2xl px-3 py-3 text-center text-sm font-semibold text-white"
            style={{ left: `${FLOW_R}%`, top: FLOW_H / 2 }}
          >
            Approved in 7 to 10 days
          </span>
          <ul
            className="absolute flex flex-col"
            style={{ left: `${FLOW_CARD_L}%`, width: `${FLOW_CARD_R - FLOW_CARD_L}%` }}
          >
            {NEXT_STEPS.map((st) => (
              <li key={st.title} className="flex items-center" style={{ height: ROW }}>
                <div className="w-full">
                  <StepCard st={st} />
                </div>
              </li>
            ))}
          </ul>
        </div>

        <div className="lg:hidden">
          <Pin>Approved in 7 to 10 days</Pin>
        </div>
        <p className="text-center text-sm text-[#4a5565]">
          Some steps may wait on another, so timing can shift. We will tell you if we need anything.
        </p>
      </div>
    </section>
  );
}

function PrimaryWelcome() {
  const { s, go, persona, role } = usePlayground();
  const primary = role === "primary";
  const returning = s.scenarios.returning && primary;
  const startLabel = returning
    ? "Continue where I left off"
    : primary
      ? "Start onboarding"
      : "Start";
  const start = () =>
    go(primary ? { name: "wizard", page: returning ? s.lastPage : "team" } : { name: "tasks" });
  const intro = returning
    ? `Pick up where you left off, at \u201c${PAGE_BY_ID[s.lastPage]?.title ?? "your last step"}\u201d. Your answers are saved.`
    : primary
      ? `Hi ${greetName(persona.name)}. We built this around your retina practice, using what our records already show, so you only confirm it and fill in the gaps.`
      : `Hi ${greetName(persona.name)}. ${CUSTOMER.primaryName} asked you to help set up the practice with McKesson. You only see the parts that are yours.`;

  return (
    <div className="flex flex-col gap-14">
      <Hero
        title={`${returning ? "Welcome back" : "Welcome"}, ${CUSTOMER.practice}`}
        intro={intro}
        items={persona.expected}
        cta={
          <Button chevron="right" onClick={start}>
            {startLabel}
          </Button>
        }
      />

      <HowItWorks />
      <HowToPrepare />
      <WhatsNext />

      <StartBar
        label={startLabel}
        text="Complete your setup in about 35 minutes."
        onClick={start}
      />
    </div>
  );
}

function RoleWelcome() {
  const { go, persona } = usePlayground();
  const first = greetName(persona.name);
  return (
    <div className="flex flex-col gap-14">
      <Hero
        eyebrow={persona.role}
        showStats={false}
        title={`Welcome, ${CUSTOMER.practice}`}
        items={persona.expected}
        intro={`Hi ${first}. ${CUSTOMER.primaryName} asked you to help set up ${CUSTOMER.practice} with McKesson. ${persona.pilotJob}`}
        cta={
          <Button chevron="right" onClick={() => go({ name: "tasks" })}>
            Start
          </Button>
        }
      />

      <HowItWorks />
      <HowToPrepare />

      <StartBar label="Start" text="Your tasks are ready." onClick={() => go({ name: "tasks" })} />
    </div>
  );
}

export function Welcome() {
  const { role } = usePlayground();
  return role === "primary" ? <PrimaryWelcome /> : <RoleWelcome />;
}
