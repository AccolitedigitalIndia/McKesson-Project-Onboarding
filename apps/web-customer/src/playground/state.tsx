// Playground state. Held in memory only: nothing is saved or sent anywhere.

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import {
  ASKS,
  SEED_ANSWERS,
  SEED_ASSIGNMENTS,
  SEED_DOCS,
  SEED_CONTACTS,
  COMMS_LOG,
  pageForStep,
} from "./data/journey";
import { PERSONAS } from "./data/personas";
import type { CoreState } from "./derive";
import type {
  Answer,
  Answers,
  Contact,
  DocState,
  PortalRoute,
  Persona,
  RoleId,
  Scenarios,
  StepId,
} from "./types";

export type View = "persona" | "portal";

export interface PGState extends CoreState {
  personaIdx: number;
  view: View;
  route: PortalRoute;
  /** The customer has started the wizard (so Welcome says "Welcome back"). */
  started: boolean;
  lastPage: string;
  readNotifs: string[];
  coachDismissed: boolean;
  postponed: string[];
  log: { when: string; text: string }[];
  customerCenterRequested: boolean;
  /** Question, document or prepare-card id -> contact id it was handed to. */
  assignments: Record<string, string>;
  /** Sections the primary contact edited and submitted over the teammate's answers. */
  overridden: string[];
  flipDir: 1 | -1;
}

export function landingRoute(persona: Persona): PortalRoute {
  void persona;
  return { name: "welcome" };
}

const DEFAULT_SCENARIOS: Scenarios = {
  rejectedDoc: false,
  wrongDoc: false,
  envelopeResent: false,
  accountReady: true,
  returning: false,
  teamAdded: true,
};

function seededDocs(on: boolean): PGState["docs"] {
  if (!on) return {};
  return Object.fromEntries(
    Object.entries(SEED_DOCS).map(([id, fileName]) => [
      id,
      { status: "pending" as const, fileName },
    ]),
  );
}

function initial(): PGState {
  return {
    personaIdx: 0,
    view: "persona",
    route: landingRoute(PERSONAS[0]),
    started: false,
    lastPage: "team",
    answers: {},
    docs: seededDocs(true),
    contacts: SEED_CONTACTS,
    signed: {},
    submitted: false,
    done: {},
    scenarios: DEFAULT_SCENARIOS,
    readNotifs: [],
    coachDismissed: false,
    postponed: [],
    log: COMMS_LOG,
    customerCenterRequested: false,
    assignments: { ...SEED_ASSIGNMENTS },
    overridden: [],
    flipDir: 1,
  };
}

/** Prefilled items start with their value and ask for confirmation. */
function withPrefills(s: PGState): PGState {
  // Patel Ophthalmology's known situation, so each role has something to do: it belongs to a GPO,
  // orders controlled substances, buys under manufacturer programs, and its license address
  // differs from the ship-to. A reviewer can change any of these in Your Situation.
  const known: Record<string, string> = {
    gpo: "Yes",
    controlled: "Yes",
    mfr: "Yes",
    licenseAddr: "No",
  };
  const answers: Answers = { ...s.answers };
  if (s.scenarios.teamAdded) {
    for (const [id, value] of Object.entries(SEED_ANSWERS)) {
      if (!answers[id]) answers[id] = { value, state: "confirmed" };
    }
  }
  for (const [id, value] of Object.entries(known)) {
    if (!answers[id]) answers[id] = { value, state: "answered" };
  }
  for (const a of ASKS) {
    if (a.prefill && !answers[a.id]) answers[a.id] = { value: a.prefill.value, state: "prefilled" };
  }
  return { ...s, answers };
}

export interface PlaygroundApi {
  s: PGState;
  persona: Persona;
  role: RoleId;
  goPersona: (idx: number) => void;
  setView: (v: View) => void;
  go: (r: PortalRoute) => void;
  /** Open the screen that holds a step, the way this role would reach it. */
  goStep: (step: StepId) => void;
  setAnswer: (id: string, a: Answer) => void;
  setDoc: (id: string, d: DocState & { reuploaded?: boolean }) => void;
  sign: (ids: string[], name: string, version: number) => void;
  addContact: (c: Omit<Contact, "id" | "status" | "completed">) => void;
  resendLink: (id: string) => void;
  setScenario: (k: keyof Scenarios, v: boolean) => void;
  assign: (itemId: string, contactId: string | null) => void;
  /** The owner edits a handed-off section directly and submits over the teammate's answers. */
  override: (sectionId: string, title: string, who: string, text?: string) => void;
  /** Undo a take-over: the item goes back to its owner. */
  giveBack: (sectionId: string, title: string, who: string) => void;
  markRead: (id: string) => void;
  markAllRead: () => void;
  dismissCoach: () => void;
  postpone: (key: string) => void;
  markDone: (key: string) => void;
  markUndone: (key: string) => void;
  /** `left` is how many items the customer chose to finish later. */
  submit: (left?: number) => void;
  saveAndExit: (page: string) => void;
  requestCustomerCenter: () => void;
  reset: () => void;
}

const Ctx = createContext<PlaygroundApi | null>(null);

export function usePlayground(): PlaygroundApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("usePlayground must be used inside PlaygroundProvider");
  return v;
}

export function PlaygroundProvider({ children }: { children: ReactNode }) {
  const [s, setS] = useState<PGState>(() => withPrefills(initial()));
  const persona = PERSONAS[s.personaIdx];

  const goPersona = useCallback((idx: number) => {
    setS((p) => {
      const n = (idx + PERSONAS.length) % PERSONAS.length;
      const dir: 1 | -1 = idx >= p.personaIdx ? 1 : -1;
      return { ...p, personaIdx: n, route: landingRoute(PERSONAS[n]), flipDir: dir };
    });
  }, []);

  const api = useMemo<PlaygroundApi>(() => {
    const now = () => "Just now";
    return {
      s,
      persona,
      role: persona.id,
      goPersona,
      setView: (view) => setS((p) => ({ ...p, view, flipDir: 1 })),
      go: (route) => setS((p) => ({ ...p, route })),
      goStep: (step) =>
        setS((p) => {
          const primary = PERSONAS[p.personaIdx].id === "primary";
          if (step === "welcome") return { ...p, route: { name: "welcome" } };
          if (step === "status") return { ...p, route: { name: "status" } };
          if (step === "review-sign")
            return {
              ...p,
              route: primary
                ? { name: "wizard", page: "sign-credit-app" }
                : { name: "sign", group: "credit" },
            };
          if (step === "gpo-sign") return { ...p, route: { name: "sign", group: "gpo" } };
          if (step === "mfr-sign") return { ...p, route: { name: "sign", group: "mfr" } };
          if (primary) {
            const page = pageForStep(step);
            return page ? { ...p, route: { name: "wizard", page: page.id } } : p;
          }
          return { ...p, route: { name: "task", step } };
        }),
      setAnswer: (id, a) =>
        setS((p) => ({ ...p, started: true, answers: { ...p.answers, [id]: a } })),
      setDoc: (id, d) => setS((p) => ({ ...p, started: true, docs: { ...p.docs, [id]: d } })),
      sign: (ids, name, version) =>
        setS((p) => {
          const signed = { ...p.signed };
          const at = new Date().toLocaleString("en-US", {
            dateStyle: "medium",
            timeStyle: "short",
          });
          for (const id of ids) signed[id] = { name, at, version };
          return {
            ...p,
            signed,
            log: [...p.log, { when: now(), text: `${name} signed ${ids.length} document(s).` }],
          };
        }),
      addContact: (c) =>
        setS((p) => ({
          ...p,
          started: true,
          contacts: [
            ...p.contacts,
            { ...c, id: `c${p.contacts.length + 1}`, status: "Invited", completed: [] },
          ],
          log: [...p.log, { when: now(), text: `You invited ${c.name}.` }],
        })),
      resendLink: (id) =>
        setS((p) => ({
          ...p,
          contacts: p.contacts.map((c) => (c.id === id ? { ...c, status: "Invited" } : c)),
        })),
      setScenario: (k, v) =>
        setS((p) => ({
          ...p,
          scenarios: { ...p.scenarios, [k]: v },
          ...(k === "teamAdded"
            ? {
                contacts: v ? SEED_CONTACTS : [],
                assignments: v ? { ...SEED_ASSIGNMENTS } : {},
                answers: v
                  ? {
                      ...p.answers,
                      ...Object.fromEntries(
                        Object.entries(SEED_ANSWERS).map(([id, value]) => [
                          id,
                          { value, state: "confirmed" as const },
                        ]),
                      ),
                    }
                  : withPrefills({
                      ...initial(),
                      scenarios: { ...DEFAULT_SCENARIOS, teamAdded: false },
                    }).answers,
                docs: v
                  ? Object.fromEntries(
                      Object.entries(SEED_DOCS).map(([id, fileName]) => [
                        id,
                        { status: "pending" as const, fileName },
                      ]),
                    )
                  : {},
              }
            : {}),
          route:
            k === "returning" && v && PERSONAS[p.personaIdx].id === "primary"
              ? { name: "welcome" }
              : p.route,
        })),
      assign: (itemId, contactId) =>
        setS((p) => {
          const assignments = { ...p.assignments };
          if (contactId) assignments[itemId] = contactId;
          else delete assignments[itemId];
          const who = p.contacts.find((c) => c.id === contactId)?.name;
          return {
            ...p,
            assignments,
            log: who ? [...p.log, { when: now(), text: `You handed an item to ${who}.` }] : p.log,
          };
        }),
      override: (sectionId, title, who, text) =>
        setS((p) => ({
          ...p,
          overridden: p.overridden.includes(sectionId)
            ? p.overridden
            : [...p.overridden, sectionId],
          log: [
            ...p.log,
            {
              when: now(),
              text: text ?? `You edited ${title} and submitted over ${who}'s answers.`,
            },
          ],
        })),
      giveBack: (sectionId, title, who) =>
        setS((p) => ({
          ...p,
          overridden: p.overridden.filter((x) => x !== sectionId),
          log: [...p.log, { when: now(), text: `You gave ${title} back to ${who}.` }],
        })),
      markRead: (id) =>
        setS((p) => (p.readNotifs.includes(id) ? p : { ...p, readNotifs: [...p.readNotifs, id] })),
      markAllRead: () =>
        setS((p) => ({
          ...p,
          readNotifs: [
            "n1",
            "n2",
            "n3",
            "n4",
            "n5",
            "n6",
            "n7",
            "n8",
            "n9",
            "n10",
            "n11",
            ...PERSONAS.map((x) => `sub-${x.id}`),
          ],
        })),
      dismissCoach: () => setS((p) => ({ ...p, coachDismissed: true })),
      postpone: (key) =>
        setS((p) => ({
          ...p,
          postponed: p.postponed.includes(key) ? p.postponed : [...p.postponed, key],
        })),
      markDone: (key) => setS((p) => ({ ...p, done: { ...p.done, [key]: true } })),
      markUndone: (key) =>
        setS((p) => {
          const rest = { ...p.done };
          delete rest[key];
          return { ...p, done: rest };
        }),
      submit: (left = 0) =>
        setS((p) => ({
          ...p,
          submitted: true,
          log: [
            ...p.log,
            {
              when: now(),
              text: left
                ? `You submitted your onboarding with ${left} ${left === 1 ? "item" : "items"} to finish later.`
                : "You submitted your onboarding.",
            },
          ],
        })),
      saveAndExit: (page) =>
        setS((p) => ({
          ...p,
          started: true,
          lastPage: page,
          route: { name: "welcome" },
          scenarios: { ...p.scenarios, returning: true },
        })),
      requestCustomerCenter: () =>
        setS((p) => ({
          ...p,
          customerCenterRequested: true,
          log: [
            ...p.log,
            { when: now(), text: "You asked for Customer Center access (separate request)." },
          ],
        })),
      reset: () =>
        setS((p) => ({
          ...withPrefills(initial()),
          personaIdx: p.personaIdx,
          view: p.view,
          route: landingRoute(PERSONAS[p.personaIdx]),
        })),
    };
  }, [s, persona, goPersona]);

  return <Ctx.Provider value={api}>{children}</Ctx.Provider>;
}
