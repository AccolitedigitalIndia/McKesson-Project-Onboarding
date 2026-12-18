// Customer Experience Playground: shared types.

export type RoleId =
  | "primary"
  | "finance"
  | "ops"
  | "regulatory"
  | "credit"
  | "gpo"
  | "manufacturer";

/** The only statuses a customer ever sees. */
export type CustomerStatus =
  | "Not started"
  | "In progress"
  | "Waiting on you"
  | "Waiting on McKesson"
  | "Done";

/** Every step of the whole journey. A role sees a subset; the rest are dimmed. */
export type StepId =
  | "invitation"
  | "welcome"
  | "situation"
  | "controlled"
  | "business"
  | "usage"
  | "flags"
  | "payment"
  | "locations"
  | "license"
  | "contacts"
  | "financial-docs"
  | "attestation"
  | "review-sign"
  | "gpo-sign"
  | "mfr-sign"
  | "mfr-email"
  | "signed"
  | "submit"
  | "status";

export interface StepDef {
  id: StepId;
  label: string;
  phase: string;
}

export interface Persona {
  id: RoleId;
  role: string;
  /** Fictional person used in the playground. */
  name: string;
  title: string;
  initials: string;
  avatarClass: string;
  background: string;
  mindset: string;
  trigger: string;
  signIn: string;
  alsoWears: string[];
  meetsPortal: string;
  jobs: string[];
  pains: string[];
  support: string[];
  pilotJob: string;
  expected: string[];
  notExpected: string[];
  /** Step labels as the persona sheet names them. */
  sheetSteps: string[];
  /** Steps this role works in, in the portal. */
  portalSteps: StepId[];
}

export type AnswerState = "prefilled" | "confirmed" | "changed" | "answered" | "dontHave";

export interface Answer {
  value: string;
  state: AnswerState;
}

export type Answers = Record<string, Answer>;

export interface HelpContent {
  /** Level 1: one short sentence in a tooltip. */
  tip: string;
  /** Level 2: where to find it and an example. */
  where: string[];
  example: string;
}

export interface Ask {
  id: string;
  page: string;
  stepId: StepId;
  label: string;
  why: string;
  type: "text" | "radio" | "select";
  options?: string[];
  prefill?: { value: string; source: string };
  /** A blocker stops Continue until it is fixed. Anything else is listed on Review. */
  blocker?: boolean;
  required?: boolean;
  placeholder?: string;
  /** Short name shown on the text field itself, when the question is a full sentence. */
  fieldLabel?: string;
  help: HelpContent;
  showIf?: (answers: Answers) => boolean;
  /** Choosing this option means "not yet": it shows the text and stays on Review until changed. */
  later?: { option: string; text: string };
  /** Returns plain-language text when the value is not right. */
  validate?: (value: string) => string | null;
}

export interface DocSlot {
  id: string;
  page: string;
  stepId: StepId;
  title: string;
  what: string;
  period: string;
  example: string;
  where: string;
  why: string;
  showIf?: (answers: Answers) => boolean;
}

export type DocState = {
  status: "none" | "pending" | "rejected" | "flagged";
  fileName?: string;
  reason?: string;
};

export type SignGroup = "credit" | "gpo" | "mfr";

export interface SignDoc {
  id: string;
  group: SignGroup;
  title: string;
  summary: string;
  optional?: boolean;
  /** Who a guarantee page applies to. */
  appliesTo?: string;
  showIf?: (answers: Answers) => boolean;
}

export type ContactStatus = "Invited" | "Active" | "Link expired";

export interface Contact {
  id: string;
  name: string;
  email: string;
  phone: string;
  role: string;
  tasks: string[];
  status: ContactStatus;
  completed: string[];
}

export interface AppNotification {
  id: string;
  roles: RoleId[];
  text: string;
  time: string;
  step: StepId;
  /** Go here instead of to the step (teammate submissions land on Team status). */
  route?: PortalRoute;
  /** Button text; defaults to "Go to this step". */
  action?: string;
}

export type PortalRoute =
  | { name: "welcome" }
  | { name: "wizard"; page: string }
  | { name: "tasks" }
  | { name: "task"; step: StepId }
  | { name: "section"; id: string }
  | { name: "myreview" }
  | { name: "team" }
  | { name: "sign"; group?: SignGroup }
  | { name: "status"; tab?: string };

export interface Scenarios {
  /** The voided check is turned back with a reason. */
  rejectedDoc: boolean;
  /** Demo: the next uploaded document is the wrong one. */
  wrongDoc: boolean;
  /** McKesson re-sent an envelope, form version changed, or a signature expired. */
  envelopeResent: boolean;
  /** McKesson has issued the account number and HIN (GPO forms can be signed). */
  accountReady: boolean;
  /** Simulation: the team is already added and sections are already handed off. */
  teamAdded: boolean;
  /** Customer came back after saving. */
  returning: boolean;
}
