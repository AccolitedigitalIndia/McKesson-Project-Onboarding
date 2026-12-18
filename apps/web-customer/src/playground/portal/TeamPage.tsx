// "Your team": one big question, "Who helps with this application?", answered with bubbles.
// Each person is a bubble with their initials; pick one to see their details. Who owns which
// category is chosen at the top of that category, so this page stays about the people.
// "Team status" is the same people, one card each, with what each of them has done.

import { SEED_ACTIVITY, STEP_LABEL } from "../data/journey";
import { useState } from "react";
import { usePlayground } from "../state";
import { groupSignedCount, stepStatus } from "../derive";
import { useMySections, useMySteps } from "./Tasks";
import type { SignGroup } from "../types";
import { Button } from "@onboard/ui";
import { Tabs, panelId, tabId } from "../ui/Tabs";
import { Avatar, cx, FOCUS, PageHeading, SidePanel, StatusChip } from "../ui/common";
import { ContactsPanel, ContactCard } from "./Contacts";
import {
  ALL_SECTIONS,
  initialsOf,
  ownerOf,
  ownerOfPage,
  ownerSummary,
  progressOfPages,
  stateOf,
} from "./owners";

export function TeamPage() {
  const { s, persona, assign, resendLink } = usePlayground();
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const open = s.contacts.find((c) => c.id === openId);

  return (
    <div className="flex flex-col gap-10">
      <section aria-label="Your team" className="flex flex-col gap-4">
        {s.contacts.length === 0 && (
          <p className="type-body-m text-mck-navy-80">
            No one yet. Add each person who will help, or skip this to do it all yourself.
          </p>
        )}
        <ul className="flex flex-wrap gap-3">
          {s.contacts.map((c) => {
            const on = c.id === openId;
            return (
              <li key={c.id}>
                <button
                  type="button"
                  aria-haspopup="dialog"
                  onClick={() => setOpenId(c.id)}
                  className={cx(
                    "flex min-h-14 cursor-pointer items-center gap-3 rounded-full border py-2 pl-2 pr-5 text-left",
                    on
                      ? "border-mck-blue-100 bg-[#eef8fe]"
                      : "border-border-default bg-white hover:bg-[#f2f8fc]",
                    FOCUS,
                  )}
                >
                  <Avatar
                    initials={initialsOf(c.name)}
                    size={40}
                    className="bg-mck-navy-100 text-sm text-white"
                  />
                  <span className="flex flex-col">
                    <span className="type-body-m text-content-brand font-semibold leading-tight">
                      {c.name}
                    </span>
                    <span className="type-body-s text-content-muted leading-tight">{c.role}</span>
                  </span>
                </button>
              </li>
            );
          })}
          <li>
            <button
              type="button"
              aria-haspopup="dialog"
              onClick={() => setAdding(true)}
              className={cx(
                "border-mck-blue-100 text-mck-blue-100 flex min-h-14 cursor-pointer items-center gap-2 rounded-full border border-dashed bg-white px-5 font-semibold hover:bg-[#f2f8fc]",
                FOCUS,
              )}
            >
              <span aria-hidden="true" className="text-xl leading-none">
                +
              </span>
              Add person
            </button>
          </li>
        </ul>
        <SidePanel open={!!open} onClose={() => setOpenId(null)} title="Person details">
          {open && (
            <ul>
              <ContactCard c={open} onResend={() => resendLink(open.id)} />
            </ul>
          )}
        </SidePanel>
        <SidePanel open={adding} onClose={() => setAdding(false)} title="Add new person">
          <ContactsPanel show="form" onAdded={() => setAdding(false)} />
        </SidePanel>
      </section>

      <section aria-labelledby="team-owns" className="flex flex-col gap-3">
        <h2 id="team-owns" className="type-h5 text-content-brand">
          Who owns what
        </h2>
        <p className="type-body-m text-mck-navy-80">
          You keep everything unless you hand a category to someone. Pick a person from the list.
        </p>
        <ul className="border-border-default divide-border-default max-w-2xl divide-y rounded-2xl border bg-white">
          {ALL_SECTIONS.map((sec) => {
            const sum = ownerSummary(s, sec, "You");
            const owner = ownerOfPage(s, sec.pages[0]);
            return (
              <li
                key={sec.id}
                className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3"
              >
                <span className="type-body-m text-content-brand font-semibold">{sec.title}</span>
                {sec.eligible.length === 0 ? (
                  <span className="type-body-m text-mck-navy-80">You</span>
                ) : (
                  <div className="relative w-full sm:w-72">
                    <label htmlFor={`own-${sec.id}`} className="sr-only">
                      Owner of {sec.title}
                    </label>
                    <select
                      id={`own-${sec.id}`}
                      value={sum.role === "Varies by part" ? "varies" : (owner?.id ?? "")}
                      onChange={(e) => {
                        for (const pid of sec.pages) assign(pid, null);
                        assign(sec.id, e.target.value || null);
                      }}
                      className={cx(
                        "border-border-default bg-surface-default text-content-brand type-body-m min-h-11 w-full cursor-pointer appearance-none truncate rounded-xl border py-2 pl-4 pr-11",
                        FOCUS,
                      )}
                    >
                      {sum.role === "Varies by part" && (
                        <option value="varies" disabled>
                          Varies by part
                        </option>
                      )}
                      <option value="">{persona.name} (you)</option>
                      {[...s.contacts]
                        .sort(
                          (x, y) =>
                            Number(sec.eligible.includes(y.role)) -
                            Number(sec.eligible.includes(x.role)),
                        )
                        .map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name} · {c.role}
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
                )}
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}

const SIGN_GROUP: Record<string, { group: SignGroup; label: string }> = {
  "Credit signatory": { group: "credit", label: "Credit agreements" },
  "GPO signatory": { group: "gpo", label: "GPO forms" },
  "Manufacturer signatory": { group: "mfr", label: "Manufacturer forms" },
};

interface Line {
  title: string;
  status: "Done" | "In progress" | "Not started";
  note: string;
}

type StatusPerson = {
  key: string;
  id?: string;
  name: string;
  role: string;
  tag: string | null;
  lines: Line[];
  /** Signers only have forms to sign, so they sit in their own group. */
  signer: boolean;
};

function MiniBar({ done, total }: { done: number; total: number }) {
  return (
    <div className="flex items-center gap-2">
      <div
        role="progressbar"
        aria-label="Parts done"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={done}
        className="bg-mck-gray-20 h-2 w-20 overflow-hidden rounded-full"
      >
        <div
          className="bg-mck-teal-60 h-full rounded-full"
          style={{ width: `${total ? (done / total) * 100 : 0}%` }}
        />
      </div>
      <span className="type-body-s text-content-muted whitespace-nowrap">
        {done} of {total}
      </span>
    </div>
  );
}

function PersonRow({ p }: { p: StatusPerson }) {
  const [open, setOpen] = useState(false);
  const done = p.lines.filter((l) => l.status === "Done").length;
  const panel = `status-${p.key}`;
  return (
    <li className="border-border-default border-t first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen(!open)}
        className={cx(
          "flex min-h-16 w-full cursor-pointer flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-left hover:bg-[#f7fbfe]",
          FOCUS,
        )}
      >
        <Avatar initials={initialsOf(p.name)} size={40} className="bg-mck-navy-100 text-white" />
        <span className="min-w-0 flex-1 basis-44">
          <span className="type-body-m text-content-brand block font-semibold">{p.name}</span>
          <span className="type-body-s text-content-muted block">
            {p.role}
            {p.tag ? ` · ${p.tag}` : ""}
          </span>
        </span>
        <MiniBar done={done} total={p.lines.length} />
        <StatusChip status={stateOf(done, p.lines.length)} />
        <span aria-hidden="true" className="text-content-muted w-4 text-center">
          {open ? "\u2212" : "+"}
        </span>
      </button>
      <div id={panel} hidden={!open} className="bg-[#f7fbfe] px-4 pb-4 pl-[4.5rem]">
        <ul className="flex flex-col gap-3 pt-3">
          {p.lines.map((l) => (
            <li key={l.title} className="flex flex-col gap-0.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="type-body-m text-content-brand font-semibold">{l.title}</span>
                <StatusChip status={l.status} />
              </div>
              <p className="type-body-s text-mck-navy-80">{l.note}</p>
            </li>
          ))}
        </ul>
      </div>
    </li>
  );
}

/** Team status: what needs a nudge first, then everyone, by person or by section. */
export function TeamStatus() {
  const { s, persona, resendLink } = usePlayground();

  const people: StatusPerson[] = [
    {
      key: "lead",
      name: persona.name,
      role: "Practice lead (you)",
      tag: null,
      signer: false,
      lines: ALL_SECTIONS.filter((sec) => !ownerOf(s, sec.id)).map<Line>((sec) => {
        const { done, total } = progressOfPages(s, sec.pages);
        return {
          title: sec.title,
          status: stateOf(done, total),
          note: s.overridden.includes(sec.id)
            ? "You edited and submitted this."
            : `${done} of ${total} done`,
        };
      }),
    },
    ...s.contacts.map<StatusPerson>((c) => {
      const lines: Line[] = ALL_SECTIONS.filter((sec) => ownerOf(s, sec.id)?.id === c.id).map(
        (sec) => {
          const { done, total } = progressOfPages(s, sec.pages);
          return {
            title: sec.title,
            status: stateOf(done, total),
            note: s.overridden.includes(sec.id)
              ? "Edited by you after their answers."
              : (SEED_ACTIVITY[sec.id] ?? `${done} of ${total} done`),
          };
        },
      );
      const sign = SIGN_GROUP[c.role];
      const sections = lines.length;
      if (sign) {
        const [n, total] = groupSignedCount(s, sign.group);
        lines.push({
          title: sign.label,
          status: n >= total ? "Done" : n === 0 ? "Not started" : "In progress",
          note: n >= total ? "All signed." : `${total - n} of ${total} still to sign.`,
        });
      }
      return {
        key: c.id,
        id: c.id,
        name: c.name,
        role: c.role,
        tag: c.status as string | null,
        lines,
        signer: sections === 0,
      };
    }),
  ].filter((p) => p.lines.length > 0);

  const all = people.flatMap((p) => p.lines);
  const finished = all.filter((l) => l.status === "Done").length;
  const stuck = s.contacts
    .filter((c) => c.status === "Link expired" || c.status === "Invited")
    .sort((a, b) => Number(b.status === "Link expired") - Number(a.status === "Link expired"));

  const doers = people.filter((p) => !p.signer);
  const signers = people.filter((p) => p.signer);

  const [tab, setTab] = useState("people");
  const sectionLines = people.flatMap((p) => p.lines.map((l) => ({ p, l })));

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <PageHeading>Team status</PageHeading>
        <p className="type-body-l text-mck-navy-80" role="status">
          {finished} of {all.length} parts done
        </p>
      </div>

      <Tabs
        prefix="team"
        label="Team status views"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "people", label: "People" },
          { id: "sections", label: "Sections" },
          {
            id: "nudge",
            label: (
              <span className="inline-flex items-center gap-2">
                Needs a nudge
                {stuck.length > 0 && (
                  <span className="bg-mck-orange-100 rounded-full px-2 text-xs font-semibold text-white">
                    {stuck.length}
                  </span>
                )}
              </span>
            ),
          },
        ]}
      />

      <div role="tabpanel" id={panelId("team", tab)} aria-labelledby={tabId("team", tab)}>
        {tab === "people" && (
          <div className="flex flex-col gap-6">
            <section aria-labelledby="fill-in" className="flex flex-col gap-2">
              <h2 id="fill-in" className="type-body-l text-content-brand font-semibold">
                Filling in sections
              </h2>
              <ul className="border-border-default overflow-hidden rounded-2xl border bg-white">
                {doers.map((p) => (
                  <PersonRow key={p.key} p={p} />
                ))}
              </ul>
            </section>
            {signers.length > 0 && (
              <section aria-labelledby="to-sign" className="flex flex-col gap-2">
                <h2 id="to-sign" className="type-body-l text-content-brand font-semibold">
                  To sign
                </h2>
                <ul className="border-border-default overflow-hidden rounded-2xl border bg-white">
                  {signers.map((p) => (
                    <PersonRow key={p.key} p={p} />
                  ))}
                </ul>
              </section>
            )}
          </div>
        )}

        {tab === "sections" && (
          <ul className="border-border-default overflow-hidden rounded-2xl border bg-white">
            {sectionLines.map(({ p, l }) => (
              <li
                key={`${p.key}-${l.title}`}
                className="border-border-default flex flex-wrap items-center gap-x-4 gap-y-1 border-t px-4 py-3 first:border-t-0"
              >
                <div className="min-w-0 flex-1 basis-48">
                  <p className="type-body-m text-content-brand font-semibold">{l.title}</p>
                  <p className="type-body-s text-mck-navy-80">{l.note}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Avatar
                    initials={initialsOf(p.name)}
                    size={28}
                    className="bg-mck-navy-100 text-white"
                  />
                  <span className="type-body-s text-content-muted">{p.name}</span>
                </div>
                <StatusChip status={l.status} />
              </li>
            ))}
          </ul>
        )}

        {tab === "nudge" &&
          (stuck.length === 0 ? (
            <p className="type-body-m text-mck-navy-80">No one needs a nudge right now.</p>
          ) : (
            <ul className="border-border-default overflow-hidden rounded-2xl border bg-white">
              {stuck.map((c) => (
                <li
                  key={c.id}
                  className="border-border-default flex flex-wrap items-center gap-x-4 gap-y-2 border-t px-4 py-3 first:border-t-0"
                >
                  <Avatar
                    initials={initialsOf(c.name)}
                    size={40}
                    className="bg-mck-navy-100 text-white"
                  />
                  <div className="min-w-0 flex-1 basis-48">
                    <p className="type-body-m text-content-brand font-semibold">{c.name}</p>
                    <p className="type-body-s text-mck-navy-80">
                      {c.status === "Link expired"
                        ? "Their link expired before they started."
                        : "They have not opened their link yet."}
                    </p>
                  </div>
                  <Button variant="secondary" onClick={() => resendLink(c.id)}>
                    Resend link<span className="sr-only"> to {c.name}</span>
                  </Button>
                </li>
              ))}
            </ul>
          ))}
      </div>
    </div>
  );
}

/** "My progress" for a teammate: the same status view Dr. Patel has, for only their own parts. */
export function MyStatus() {
  const { s } = usePlayground();
  const sections = useMySections();
  const steps = useMySteps();
  const lines: Line[] = [
    ...sections.map<Line>((sec) => {
      const { done, total } = progressOfPages(s, sec.pages);
      return { title: sec.title, status: stateOf(done, total), note: `${done} of ${total} done` };
    }),
    ...steps.map<Line>((st) => {
      const v = stepStatus(st, s);
      return {
        title: STEP_LABEL[st],
        status: v === "Done" ? "Done" : v === "Not started" ? "Not started" : "In progress",
        note:
          v === "Done" ? "Finished." : v === "Not started" ? "Not started yet." : "In progress.",
      };
    }),
  ];
  const finished = lines.filter((l) => l.status === "Done").length;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <PageHeading>My progress</PageHeading>
        <p className="type-body-l text-mck-navy-80" role="status">
          {lines.length === 0
            ? "Nothing is assigned to you yet."
            : `${finished} of ${lines.length} parts done`}
        </p>
      </div>
      {lines.length > 0 && (
        <ul className="border-border-default overflow-hidden rounded-2xl border bg-white">
          {lines.map((l) => (
            <li
              key={l.title}
              className="border-border-default flex flex-wrap items-center gap-x-4 gap-y-1 border-t px-4 py-3 first:border-t-0"
            >
              <div className="min-w-0 flex-1 basis-48">
                <p className="type-body-m text-content-brand font-semibold">{l.title}</p>
                <p className="type-body-s text-mck-navy-80">{l.note}</p>
              </div>
              <StatusChip status={l.status} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
