// Pure functions that turn playground state into what the customer sees.

import { ASKS, DOCS, STEPS, signDocsFor, stepApplies, visibleAsks } from "./data/journey";
import { PERSONA_BY_ID } from "./data/personas";
import type {
  Answers,
  Contact,
  CustomerStatus,
  DocState,
  RoleId,
  Scenarios,
  SignGroup,
  StepId,
} from "./types";

export interface SignedRecord {
  name: string;
  at: string;
  version: number;
}

export interface CoreState {
  answers: Answers;
  docs: Record<string, DocState & { reuploaded?: boolean }>;
  contacts: Contact[];
  signed: Record<string, SignedRecord>;
  submitted: boolean;
  done: Record<string, boolean>;
  scenarios: Scenarios;
}

export const REJECTION_REASON =
  "The routing number is hard to read, and it does not match the one on your payment details. Upload a clearer photo or a bank letter.";

export function effectiveDoc(s: CoreState, id: string): DocState {
  const d = s.docs[id];
  if (id === "voided" && s.scenarios.rejectedDoc && !d?.reuploaded) {
    return { status: "rejected", fileName: "voided-check.jpg", reason: REJECTION_REASON };
  }
  return d ?? { status: "none" };
}

export function isSigned(s: CoreState, id: string, group: SignGroup): boolean {
  const rec = s.signed[id];
  if (!rec) return false;
  const needsNew = s.scenarios.envelopeResent && (group === "credit" || group === "gpo");
  return !needsNew || rec.version === 2;
}

export function groupSigned(s: CoreState, group: SignGroup): boolean {
  return signDocsFor(group, s.answers)
    .filter((d) => !d.optional)
    .every((d) => isSigned(s, d.id, group));
}

export function groupSignedCount(s: CoreState, group: SignGroup): [number, number] {
  const docs = signDocsFor(group, s.answers).filter((d) => !d.optional);
  return [docs.filter((d) => isSigned(s, d.id, group)).length, docs.length];
}

const ANSWERED = new Set(["confirmed", "changed", "answered", "dontHave"]);

export function stepStatus(step: StepId, s: CoreState): CustomerStatus {
  switch (step) {
    case "invitation":
    case "welcome":
      return "Done";
    case "contacts":
      return s.contacts.some((c) => c.role === "Credit signatory") ? "Done" : "In progress";
    case "review-sign": {
      const [n, total] = groupSignedCount(s, "credit");
      if (n === total) return "Done";
      if (s.scenarios.envelopeResent) return "Waiting on you";
      return n > 0 ? "In progress" : "Not started";
    }
    case "gpo-sign": {
      if (!s.scenarios.accountReady) return "Waiting on McKesson";
      return groupSigned(s, "gpo") ? "Done" : "Waiting on you";
    }
    case "mfr-sign":
      return groupSigned(s, "mfr") ? "Done" : "Waiting on you";
    case "mfr-email":
      return s.done[step] ? "Done" : "Waiting on you";
    case "signed":
      return groupSigned(s, "credit") ? "Done" : "Not started";
    case "submit":
      return s.submitted ? "Done" : "Not started";
    case "status":
      return s.submitted ? "Waiting on McKesson" : "Not started";
    default:
      break;
  }
  const asks = ASKS.filter(
    (x) => x.stepId === step && x.page && (!x.showIf || x.showIf(s.answers)),
  );
  const docs = DOCS.filter((d) => d.stepId === step && (!d.showIf || d.showIf(s.answers)));
  const total = asks.length + docs.length;
  if (total === 0) return "Done";
  const askDone = asks.filter((x) => ANSWERED.has(s.answers[x.id]?.state ?? "")).length;
  const docStates = docs.map((d) => effectiveDoc(s, d.id).status);
  if (docStates.includes("rejected")) return "Waiting on you";
  const docPending = docStates.filter((x) => x === "pending").length;
  const docDone = docPending + docStates.filter((x) => x === "flagged").length;
  const n = askDone + docDone;
  if (n === 0) return "Not started";
  if (n < total) return "In progress";
  return docPending > 0 ? "Waiting on McKesson" : "Done";
}

const NOT_PROGRESS: StepId[] = ["invitation", "welcome", "status", "signed", "submit"];

export function applicableSteps(role: RoleId, s: CoreState): StepId[] {
  return PERSONA_BY_ID[role].portalSteps.filter((st) => stepApplies(st, s.answers));
}

export function progressPercent(role: RoleId, s: CoreState): number {
  const steps = applicableSteps(role, s).filter((st) => !NOT_PROGRESS.includes(st));
  if (steps.length === 0) return 100;
  const done = steps.filter((st) => {
    const v = stepStatus(st, s);
    return v === "Done" || v === "Waiting on McKesson";
  }).length;
  return Math.round((done / steps.length) * 100);
}

export function minutesLeft(percent: number): number {
  return Math.max(0, Math.round(35 * (1 - percent / 100)));
}

/** True when an answer is still unconfirmed or missing for a visible question. */
export function missingAsks(s: CoreState) {
  return ASKS.filter((x) => {
    if (x.showIf && !x.showIf(s.answers)) return false;
    const st = s.answers[x.id]?.state;
    return !st || st === "prefilled";
  });
}

export function flaggedAsks(s: CoreState) {
  return ASKS.filter((x) => s.answers[x.id]?.state === "dontHave");
}

export function ownerLabel(role: RoleId | "mckesson"): string {
  return role === "mckesson" ? "McKesson" : PERSONA_BY_ID[role].role;
}

export interface StatusItem {
  id: string;
  tab: string;
  title: string;
  area: string;
  owner: RoleId | "mckesson";
  status: CustomerStatus;
}

export function statusItems(s: CoreState): StatusItem[] {
  const st = (x: StepId) => stepStatus(x, s);
  const items: StatusItem[] = [
    {
      id: "p1",
      tab: "Pricing",
      title: "Contract pricing set up",
      area: "Pricing",
      owner: "mckesson",
      status: s.submitted ? "Waiting on McKesson" : "Not started",
    },
    {
      id: "p2",
      tab: "Pricing",
      title: "Review your pricing summary",
      area: "Pricing",
      owner: "primary",
      status: s.submitted ? "Waiting on you" : "Not started",
    },
    {
      id: "a1",
      tab: "Account",
      title: "Business information",
      area: "Account",
      owner: "primary",
      status: st("business"),
    },
    {
      id: "a2",
      tab: "Account",
      title: "Ship-to location",
      area: "Account",
      owner: "primary",
      status: st("locations"),
    },
    {
      id: "a3",
      tab: "Account",
      title: "Account number and HIN",
      area: "Account",
      owner: "mckesson",
      status: s.scenarios.accountReady ? "Done" : "Waiting on McKesson",
    },
    {
      id: "c1",
      tab: "Credit",
      title: "Financial documents",
      area: "Credit",
      owner: "finance",
      status: st("financial-docs"),
    },
    {
      id: "c2",
      tab: "Credit",
      title: "Voided check or bank letter",
      area: "Credit",
      owner: "finance",
      status: (() => {
        const v = effectiveDoc(s, "voided").status;
        return v === "pending"
          ? "Waiting on McKesson"
          : v === "rejected"
            ? "Waiting on you"
            : v === "flagged"
              ? "In progress"
              : "Not started";
      })(),
    },
    {
      id: "c3",
      tab: "Credit",
      title: "Credit agreements",
      area: "Credit",
      owner: "credit",
      status: st("review-sign"),
    },
    {
      id: "r1",
      tab: "Regulatory",
      title: "License and DEA",
      area: "Regulatory",
      owner: "regulatory",
      status: st("license"),
    },
    {
      id: "t1",
      tab: "Technology",
      title: "Ordering and program setup",
      area: "Technology",
      owner: "ops",
      status: st("usage"),
    },
    {
      id: "k1",
      tab: "Contract",
      title: "Signed copies on file",
      area: "Contract",
      owner: "primary",
      status: st("signed"),
    },
  ];
  if (stepApplies("attestation", s.answers))
    items.push({
      id: "r2",
      tab: "Regulatory",
      title: "Letter of attestation",
      area: "Regulatory",
      owner: "regulatory",
      status: st("attestation"),
    });
  if (stepApplies("gpo-sign", s.answers))
    items.push({
      id: "k2",
      tab: "Contract",
      title: "GPO packet",
      area: "Contract",
      owner: "gpo",
      status: st("gpo-sign"),
    });
  if (stepApplies("mfr-sign", s.answers))
    items.push({
      id: "k3",
      tab: "Contract",
      title: "Manufacturer forms",
      area: "Contract",
      owner: "manufacturer",
      status: st("mfr-sign"),
    });
  return items;
}

export function stepLabel(step: StepId): string {
  return STEPS.find((x) => x.id === step)?.label ?? step;
}

export { visibleAsks };
