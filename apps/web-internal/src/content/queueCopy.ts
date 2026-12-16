// Command Center "My Queue" copy. Wording follows the Command Center prototype (v5,
// "mckesson-case-details.html"); the Figma "UI – Dashboard" pass may change it.

import type { QueueTab } from "@mckesson/api-types";

export const QUEUE = {
  heroLabel: "Command Center summary",
  welcome: (name: string) => `Welcome, ${name}`,
  viewAs: "Dashboard for",
  tabsLabel: "Queue views",
  tableLabel: (tab: string) => `${tab} cases`,
  loading: "Loading your queue…",
  loadFailed: "We couldn't load your queue.",
  refreshFailed: "We couldn't refresh your queue. You're seeing the last loaded data.",
  retry: "Try again",
  reference: (ref: string) => `Reference: ${ref}`,
  showing: (from: number, to: number, total: number, noun: string) =>
    total ? `Showing ${from}-${to} of ${total} ${noun}` : `Showing 0 ${noun}`,
  ofPages: (n: number) => `of ${n} ${n === 1 ? "page" : "pages"}`,
  page: "Page",
  previousPage: "Previous page",
  nextPage: "Next page",
  filtered: " (filtered)",
  noMatchTitle: "No cases match the current filters",
  clearAllFilters: "Clear all filters",
  clearAll: "Clear all",
  filterBy: (n: number) => (n ? `Filter By (${n})` : "Filter By"),
  search: "Search",
  searchLabel: "Search by customer or case number",
  viewAsList: "Table",
  viewAsCards: "Cards",
  viewToggle: "View as",
  showingArchived: "Showing: Archived cases",
  staleTitle: "Salesforce data may be out of date",
  staleBody: (when: string) =>
    `Last successful sync ${when}. Queue status may not reflect recent changes.`,
  retrySync: "Retry sync",
  viewDetails: "View details",
  open: (practice: string, next: string) => `${practice}. Next step: ${next}`,
  noQueueTitle: "Your role doesn't have a queue",
  noQueueBody: "There is no dashboard for your role yet.",
} as const;

export const COLUMNS = {
  practice: "Practice",
  priority: "Priority",
  priorityInfo:
    "Priority, with the estimated annual spend next to it. Sorts by value, largest first.",
  progress: "Progress",
  status: "Status",
  statusInfo: "Whether the case is on pace for its go-live date.",
  slaPaused: "SLA paused",
  age: "Queue Time",
  ageInfo: "How long the case has been with its current team.",
  timeWith: (fn: string) => `Time with ${fn}`,
  timeWithInfo: (fn: string) => `Days the case has been in ${fn}'s queue.`,
  blocker: "Blocker",
  goLive: "Go-Live",
  pastDue: "past due",
  next: "Next Action",
  owner: "Owner",
  onboardingOwner: "Onboarding Owner",
  outcome: "Outcome",
  closedOn: "Closed on",
  value: "Value",
  size: "Size",
  expectedArrival: "Expected arrival",
  salesRep: "Sales rep",
  enrollment: "Enrollment status",
  packets: "Manufacturer packets",
  packetsInfo:
    "The forms each manufacturer needs for this practice, and where each one stands: not sent, sent to the manufacturer, or response received.",
  handoff: "Handoff",
  dataPackage: "Data package",
  dataPackageValue: (fields: number, got: number, total: number) =>
    `${fields} fields, ${got} of ${total} documents`,
  issues: "Issues to review",
  issuesInfo:
    "Differences between the sales opportunity and the enriched data. Resolve or override each one before you release the case.",
  issuesOpen: (n: number) => `${n} unresolved`,
  noIssues: "No open issues",
  waitingOn: "Waiting on",
  stage: "Case status",
  moreIssues: (n: number) => `${n} more ${n === 1 ? "issue" : "issues"}`,
  notBlocked: "–",
  assign: "Assign",
  assignOwner: (practice: string) => `Assign owner: ${practice}`,
  changeOwner: (owner: string, practice: string) => `Change owner, currently ${owner}: ${practice}`,
  reassignedTag: "Reassigned to Team Lead",
  unassigned: "Unassigned",
  creditDeclined: "Credit declined",
  waitingSub: (owner: string, waiting: string) => `${owner} · waiting on ${waiting}`,
} as const;

export const EXPANDED = {
  priority: "Priority",
  status: "Status",
  overallProgress: "Overall Progress",
  progressOf: (practice: string) => `${practice} overall progress`,
  estimatedValue: "Estimated Value",
  specialty: "Field/Specialty",
  goLive: "Go Live",
  queueTime: "Queue Time",
  underADay: "Less than a day",
  nextActionDate: "Next Action Date",
  blocker: "Blocker",
  noBlocker: "No blocker",
  nextAction: "Next Action",
  reassignedBody: "Previous owner left the group",
  viewFullDetails: "View Full Details",
  // Column keys the open row already shows, so a column hidden for lack of space is not repeated.
  shown: [
    "practice",
    "priority",
    "progress",
    "sla",
    "age",
    "blocker",
    "next",
    "goLive",
    "value",
  ] as readonly string[],
  functionStatus: { ok: "On Track", at_risk: "At Risk", blocked: "Overdue" },
  declineTitle: "Credit declined this customer. Reach out to let them know.",
  functionLabels: {
    customer: "Customer Response",
    credit: "Credit & Underwriting",
    mdm: "MDM & Identity",
    gpo: "GPO Enrollment",
    tech: "Technology",
    onboarding: "Onboarding",
    sales: "Sales",
  },
} as const;

export const ACTIONS = {
  startOnboarding: "Start Onboarding",
  assignTitle: "Assign owner",
  assignBody: (practice: string) =>
    `Choose the specialist who will run the onboarding for ${practice}.`,
  assignLegend: "Specialist",
  assignNone: "No specialist is available for this case.",
  assignFailed: "The owner wasn't changed. Try again.",
  assignSave: "Assign owner",
  assignCancel: "Cancel",
  assignOpenCases: (n: number) => `${n} open ${n === 1 ? "case" : "cases"}`,
  working: "Saving…",
  assigned: (practice: string, owner: string) => `${practice} is now assigned to ${owner}.`,
  released: (practice: string) =>
    `Onboarding has started for ${practice}. It is now In Progress, in your Active tab, and the customer has been sent their invitation.`,
  failed: "That didn't work. Refresh the queue and try again.",
  notAllowed:
    "Someone else changed this case before you did, so nothing was changed. The queue has been refreshed.",
  notPermitted: "You don't have permission to do that.",
  dismiss: "Dismiss",
} as const;

export const FILTERS = {
  title: "Filters",
  summary: (tab: string, n: number) => `${tab} · ${n} cases`,
  show: "Show",
  showOpen: "Open cases",
  showArchived: (n: number) => `Archived cases (${n})`,
  status: "Milestone",
  allStatuses: "All",
  owner: "Owner",
  allOwners: "All",
  age: "Queue Time",
  anyAge: "All",
  ageBuckets: { lt3: "Under 3 days", "3to7": "3 to 7 days", gt7: "Over 7 days" },
  health: "Status",
  anyHealth: "All",
  blocker: "Blocker",
  anyBlocker: "All",
  blockedBy: (team: string) => `Blocked by ${team}`,
  stalled: "No recent progress",
  notBlocked: "Not blocked",
  waiting: "Waiting on",
  anyWaiting: "All",
  waitingCustomer: "Customer",
  waitingMckesson: "McKesson",
  priority: "Priority",
  anyPriority: "All",
  customer: "Customer",
  allCustomers: "All",
  flags: {
    unassigned: "Unassigned",
    open_issues: "Open issues",
    overdue_issues: "Overdue items",
    blocked: "Blocked",
    reassigned: "Reassigned to Team Lead",
    waiting_customer: "Waiting on customer",
  },
  clearAll: "Clear all",
  cancel: "Cancel",
  viewResults: "View Results",
  clear: "Clear",
  noMatches: "No matching cases",
} as const;

export const NOTIFICATIONS_COPY = {
  button: (unread: number) => (unread ? `Notifications, ${unread} unread` : "Notifications"),
  title: "Notifications",
  show: "Show",
  all: "All Notifications",
  unread: "Unread",
  unreadSection: "Unread",
  readSection: "Earlier",
  markAllRead: "Mark all as read",
  empty: "No notifications yet.",
  caughtUp: "You're all caught up.",
  loadFailed: "We couldn't load your notifications.",
  markFailed: "We couldn't mark that as read. Try again.",
  close: "Close notifications",
  ago: (hours: number) =>
    hours < 1
      ? "Just now"
      : hours < 24
        ? `${Math.floor(hours)}h ago`
        : `${Math.floor(hours / 24)}d ago`,
} as const;

// Where "Start Onboarding" leads. The page itself is not built yet.
export const START_ONBOARDING_PLACEHOLDER = {
  title: "Start onboarding is coming soon",
  body: "This is where you'll review the customer's details and start their onboarding. The page isn't built yet.",
  back: "Back to My Queue",
} as const;

export const CASE_PLACEHOLDER = {
  title: "Case details are coming soon",
  body: "The case page isn't built yet. Your queue shows each case's status and next action for now.",
  back: "Back to My Queue",
} as const;

export const TAB_LABELS: Record<QueueTab, string> = {
  my_queue: "My Queue",
  all_onboarding: "All Onboarding",
  archived: "Archived",
  team_overview: "Team Overview",
  incoming: "Incoming",
  credit_queue: "Credit Queue",
  gpo_queue: "GPO Queue",
  start_onboarding: "Start Onboarding",
  pending: "Active", // Sales / Account Manager; the tab id stays "pending"
  mdm_queue: "MDM Queue",
};
