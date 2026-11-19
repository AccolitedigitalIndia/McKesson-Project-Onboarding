// Demo data for the Command Center dashboard.
// Source: Figma "UI - Dashboard" frames 135:46831 (table view) and 146:51523
// (card view). Replaced by live data once the I1 service layer exposes
// GET /pipeline/metrics and an enriched accounts list.

export const SLA_STATUSES = ["on_track", "overdue", "at_risk"] as const;
export type SlaStatus = (typeof SLA_STATUSES)[number];

export const SLA_LABELS: Record<SlaStatus, string> = {
  on_track: "On Track",
  overdue: "Overdue",
  at_risk: "At Risk",
};

export const PRIORITIES = ["Standard", "High", "Critical"] as const;
export type Priority = (typeof PRIORITIES)[number];

/** Internal McKesson teams an onboarding can get stuck with. */
export const TEAMS = ["Credit", "MDM", "GPO", "Tech"] as const;
export type Team = (typeof TEAMS)[number];

export interface StageProgress {
  label: string;
  percent: number;
}

export interface Account {
  id: string;
  practice: string;
  field: string;
  priority: Priority;
  /** Overall progress, 0–100. */
  progress: number;
  sla: SlaStatus;
  /** Team currently holding the account up; null when nothing is blocking. */
  blockerTeam: Team | null;
  /** Human-readable blocker; null when nothing is blocking. */
  blocker: string | null;
  /** Recommended next step for the onboarding specialist. */
  nextAction: string;
  /** ISO-8601 date (yyyy-mm-dd). */
  goLive: string;
  stages: StageProgress[];
}

export interface DashboardUser {
  name: string;
  role: string;
  /** Practice shown in the account menu. */
  accountName: string;
  accountInitials: string;
}

export interface TeamStuck {
  team: Team;
  atRisk: number;
  total: number;
}

export interface DashboardSummary {
  activeOnboardings: number;
  needAttention: number;
  overdue: number;
  atRisk: number;
  onTrack: number;
  /** Pre-formatted, e.g. "$18.4M". */
  pipelineValue: string;
  stuckByTeam: TeamStuck[];
  topDelay: { team: Team; atRisk: number; total: number };
}

export const MOCK_USER: DashboardUser = {
  name: "Tiffany Ritz",
  role: "Onboarding Specialist",
  accountName: "Patel Ophthalmology",
  accountInitials: "DT",
};

export const MOCK_SUMMARY: DashboardSummary = {
  activeOnboardings: 15,
  needAttention: 5,
  overdue: 3,
  atRisk: 3,
  onTrack: 10,
  pipelineValue: "$18.4M",
  stuckByTeam: [
    { team: "Credit", atRisk: 4, total: 12 },
    { team: "MDM", atRisk: 1, total: 8 },
    { team: "GPO", atRisk: 2, total: 6 },
    { team: "Tech", atRisk: 0, total: 4 },
  ],
  topDelay: { team: "Credit", atRisk: 4, total: 6 },
};

const STAGE_LABELS = [
  "Customer Response",
  "Credit & Underwriting",
  "MDM & Identity",
  "GPO Enrollment",
  "Technology",
] as const;

function stages(percents: [number, number, number, number, number]): StageProgress[] {
  return STAGE_LABELS.map((label, i) => ({ label, percent: percents[i] ?? 0 }));
}

const WAITING = "Waiting on customer - corrected bank reference";
const HIN = "HIN pending at HIBCC - GPO forms locked";

export const MOCK_ACCOUNTS: Account[] = [
  {
    id: "acct-01",
    practice: "Whitfield Cardiology",
    field: "Cardiology",
    priority: "Standard",
    progress: 50,
    sla: "on_track",
    blockerTeam: "Credit",
    blocker: WAITING,
    nextAction: "Follow up with customer",
    goLive: "2026-05-02",
    stages: stages([60, 40, 50, 30, 20]),
  },
  {
    id: "acct-02",
    practice: "Brown Family Medicine",
    field: "Family Medicine",
    priority: "High",
    progress: 72,
    sla: "overdue",
    blockerTeam: "GPO",
    blocker: "GPO forms locked - awaiting group ID",
    nextAction: "Start Onboarding",
    goLive: "2026-05-02",
    stages: stages([100, 80, 70, 40, 60]),
  },
  {
    id: "acct-03",
    practice: "Reyes Orthopedics",
    field: "Orthopedics",
    priority: "Standard",
    progress: 50,
    sla: "on_track",
    blockerTeam: "MDM",
    blocker: HIN,
    nextAction: "Check HIN status with MDM",
    goLive: "2026-05-02",
    stages: stages([90, 60, 20, 30, 50]),
  },
  {
    id: "acct-04",
    practice: "Chen Dermatology",
    field: "Dermatology",
    priority: "Standard",
    progress: 50,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Confirm go-live date",
    goLive: "2026-05-02",
    stages: stages([100, 70, 60, 30, 30]),
  },
  {
    id: "acct-05",
    practice: "Okafor Pediatrics",
    field: "Pediatrics",
    priority: "Critical",
    progress: 38,
    sla: "at_risk",
    blockerTeam: "Credit",
    blocker: "Credit review stalled - missing financials",
    nextAction: "Escalate to Credit",
    goLive: "2026-04-18",
    stages: stages([100, 20, 40, 10, 20]),
  },
  {
    id: "acct-06",
    practice: "Lindqvist Internal Medicine",
    field: "Internal Medicine",
    priority: "Standard",
    progress: 64,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Schedule training call",
    goLive: "2026-06-12",
    stages: stages([100, 90, 70, 40, 20]),
  },
  {
    id: "acct-07",
    practice: "Marlow Eye Associates",
    field: "Ophthalmology",
    priority: "High",
    progress: 41,
    sla: "at_risk",
    blockerTeam: "Credit",
    blocker: "Credit limit approval pending",
    nextAction: "Escalate to Credit",
    goLive: "2026-05-20",
    stages: stages([100, 30, 40, 20, 10]),
  },
  {
    id: "acct-08",
    practice: "Nguyen Urgent Care",
    field: "Urgent Care",
    priority: "Standard",
    progress: 82,
    sla: "on_track",
    blockerTeam: "Tech",
    blocker: "EDI test file awaiting customer sign-off",
    nextAction: "Send EDI test results",
    goLive: "2026-04-30",
    stages: stages([100, 100, 90, 80, 40]),
  },
  {
    id: "acct-09",
    practice: "Hartwell Oncology",
    field: "Oncology",
    priority: "Critical",
    progress: 29,
    sla: "overdue",
    blockerTeam: "MDM",
    blocker: "Duplicate customer record under review",
    nextAction: "Ask MDM to merge records",
    goLive: "2026-04-10",
    stages: stages([80, 30, 10, 10, 10]),
  },
  {
    id: "acct-10",
    practice: "Sato Women's Health",
    field: "OB/GYN",
    priority: "Standard",
    progress: 55,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Confirm go-live date",
    goLive: "2026-05-28",
    stages: stages([100, 70, 50, 40, 30]),
  },
  {
    id: "acct-11",
    practice: "Delgado Pain Management",
    field: "Pain Management",
    priority: "High",
    progress: 34,
    sla: "at_risk",
    blockerTeam: "GPO",
    blocker: "GPO enrollment rejected - tax ID mismatch",
    nextAction: "Resubmit GPO enrollment",
    goLive: "2026-05-09",
    stages: stages([90, 50, 40, 10, 10]),
  },
  {
    id: "acct-12",
    practice: "Abernathy Podiatry",
    field: "Podiatry",
    priority: "Standard",
    progress: 77,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Schedule training call",
    goLive: "2026-04-24",
    stages: stages([100, 100, 80, 60, 40]),
  },
  {
    id: "acct-13",
    practice: "Kowalski Neurology",
    field: "Neurology",
    priority: "Standard",
    progress: 46,
    sla: "overdue",
    blockerTeam: "Credit",
    blocker: WAITING,
    nextAction: "Follow up with customer",
    goLive: "2026-05-15",
    stages: stages([70, 40, 50, 30, 40]),
  },
  {
    id: "acct-14",
    practice: "Rivera Pulmonology",
    field: "Pulmonology",
    priority: "Standard",
    progress: 68,
    sla: "on_track",
    blockerTeam: "Tech",
    blocker: "Ordering portal access not provisioned",
    nextAction: "Request portal access",
    goLive: "2026-06-03",
    stages: stages([100, 90, 70, 50, 30]),
  },
  {
    id: "acct-15",
    practice: "Patel Ophthalmology",
    field: "Ophthalmology",
    priority: "High",
    progress: 60,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Confirm go-live date",
    goLive: "2026-05-06",
    stages: stages([100, 80, 60, 40, 20]),
  },
  {
    id: "acct-16",
    practice: "Thompson Gastroenterology",
    field: "Gastroenterology",
    priority: "Standard",
    progress: 52,
    sla: "on_track",
    blockerTeam: "MDM",
    blocker: HIN,
    nextAction: "Check HIN status with MDM",
    goLive: "2026-06-18",
    stages: stages([90, 60, 20, 40, 50]),
  },
  {
    id: "acct-17",
    practice: "Ibrahim Rheumatology",
    field: "Rheumatology",
    priority: "Standard",
    progress: 44,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Schedule training call",
    goLive: "2026-06-25",
    stages: stages([100, 60, 40, 30, 20]),
  },
  {
    id: "acct-18",
    practice: "Fitzgerald Urology",
    field: "Urology",
    priority: "High",
    progress: 58,
    sla: "on_track",
    blockerTeam: "GPO",
    blocker: "Waiting on GPO membership confirmation",
    nextAction: "Chase GPO confirmation",
    goLive: "2026-05-30",
    stages: stages([100, 80, 60, 30, 20]),
  },
  {
    id: "acct-19",
    practice: "Yamamoto Allergy & Asthma",
    field: "Allergy",
    priority: "Standard",
    progress: 71,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Confirm go-live date",
    goLive: "2026-05-11",
    stages: stages([100, 90, 70, 50, 40]),
  },
  {
    id: "acct-20",
    practice: "Castellano ENT",
    field: "ENT",
    priority: "Standard",
    progress: 36,
    sla: "at_risk",
    blockerTeam: "MDM",
    blocker: "Address validation failed - needs customer fix",
    nextAction: "Follow up with customer",
    goLive: "2026-05-22",
    stages: stages([60, 30, 20, 10, 10]),
  },
  {
    id: "acct-21",
    practice: "Bergstrom Endocrinology",
    field: "Endocrinology",
    priority: "Standard",
    progress: 63,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Schedule training call",
    goLive: "2026-06-08",
    stages: stages([100, 80, 60, 40, 30]),
  },
  {
    id: "acct-22",
    practice: "Oyelaran Hematology",
    field: "Hematology",
    priority: "High",
    progress: 49,
    sla: "overdue",
    blockerTeam: "Credit",
    blocker: "Credit hold - past-due balance on prior account",
    nextAction: "Escalate to Credit",
    goLive: "2026-04-28",
    stages: stages([100, 30, 50, 30, 30]),
  },
  {
    id: "acct-23",
    practice: "Whitfield Cardiology - North",
    field: "Cardiology",
    priority: "Standard",
    progress: 57,
    sla: "on_track",
    blockerTeam: "Tech",
    blocker: "Integration credentials expired",
    nextAction: "Reissue integration credentials",
    goLive: "2026-06-14",
    stages: stages([100, 80, 60, 30, 30]),
  },
  {
    id: "acct-24",
    practice: "Morales Behavioral Health",
    field: "Behavioral Health",
    priority: "Standard",
    progress: 66,
    sla: "on_track",
    blockerTeam: null,
    blocker: null,
    nextAction: "Confirm go-live date",
    goLive: "2026-06-20",
    stages: stages([100, 90, 70, 40, 30]),
  },
];
