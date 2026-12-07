import type { QueueCase } from "@onboard/api-types";
import { ArrowForwardGlyph, Button, ButtonLink, IconButtonLink } from "@onboard/ui";
import { ACTIONS, EXPANDED, QUEUE } from "../../content/queueCopy";
import type { QueueRole } from "./roles";

// What a role does with a case from the queue: "Start Onboarding" (a link to the page where
// onboarding is started), "Pick up" (done in place), and the link to the case. Assigning an owner lives in the Owner column.

export interface CaseActionHandlers {
  /** The role whose dashboard this is: it decides which actions a case offers. */
  role: QueueRole;
  onPickUp: (c: QueueCase) => void;
  busyId: string | null;
  /** Any action in flight: every action button waits, so no result is lost. */
  pending: boolean;
}

/** "Start Onboarding" (Figma "UI – Dashboard" list, 2305:53729): a link to the page where
 * onboarding is started for the customer. Shown to the Sales / Account Manager on a case that
 * is ready for them to release (`release` in `c.actions`, decided by the server), and to the
 * Onboarding Specialist and the Onboarding Team Lead on a case that has not started. No other
 * role has it. Nothing is started from the dashboard itself. */
const STARTS_ONBOARDING: readonly QueueRole[] = ["onboarding.specialist", "onboarding.team_lead"];

function startsOnboarding(c: QueueCase, role: QueueRole): boolean {
  if (c.actions.includes("release")) return true;
  return c.status === "not_started" && STARTS_ONBOARDING.includes(role);
}

/** The main button for a case, if the caller has one (else null). */
export function PrimaryAction({
  c,
  handlers,
  size = "sm",
}: {
  c: QueueCase;
  handlers: CaseActionHandlers;
  size?: "sm" | "md";
}) {
  const busy = handlers.busyId === c.id;
  const variant = size === "sm" ? "tertiary" : "primary";
  if (c.actions.includes("pick_up_handoff"))
    return (
      <Button variant={variant} disabled={handlers.pending} onClick={() => handlers.onPickUp(c)}>
        {busy ? ACTIONS.working : ACTIONS.pickUp}
      </Button>
    );
  if (startsOnboarding(c, handlers.role))
    return (
      <ButtonLink variant={variant} to="/internal/cases/$caseId/start" params={{ caseId: c.id }}>
        {ACTIONS.startOnboarding}
      </ButtonLink>
    );
  if (c.status === "ready_for_review" && c.releaseIssueCount > 0)
    return (
      <ButtonLink variant="secondary" to="/internal/cases/$caseId" params={{ caseId: c.id }}>
        {ACTIONS.reviewIssues}
      </ButtonLink>
    );
  return null;
}

/** Last cell of a row: the arrow to the case. */
export function RowActions({ c }: { c: QueueCase }) {
  return (
    <span className="flex items-center justify-end">
      <IconButtonLink
        to="/internal/cases/$caseId"
        params={{ caseId: c.id }}
        icon={ArrowForwardGlyph}
        label={QUEUE.open(c.practice, c.nextAction.label)}
      />
    </span>
  );
}

/** Over the row's end, in place of Go-Live and the arrow (Figma "Start Onboarding"): the role's
 * action, or "Start Onboarding" for a case that has not started, or null when the case has
 * neither. A function, not a component: the table draws its white fade over the row's end only when
 * this returns something, so a row with no action keeps its arrow clear and clickable. */
export function rowCallToAction(c: QueueCase, handlers: CaseActionHandlers) {
  if (!c.actions.includes("pick_up_handoff") && !startsOnboarding(c, handlers.role)) return null;
  return <PrimaryAction c={c} handlers={handlers} />;
}

/** The link to the case, after the role's own action if the case has one: "View details" on a
 * card, the small "View Full Details" in an open row's heading (`label="full"`). */
export function DetailsLink({
  c,
  handlers,
  label = "short",
}: {
  c: QueueCase;
  handlers: CaseActionHandlers;
  label?: "short" | "full";
}) {
  const full = label === "full";
  return (
    <span className="flex flex-wrap items-center justify-end gap-3">
      <PrimaryAction c={c} handlers={handlers} size={full ? "sm" : "md"} />
      <ButtonLink
        variant="secondary"
        compact={full}
        to="/internal/cases/$caseId"
        params={{ caseId: c.id }}
      >
        {full ? EXPANDED.viewFullDetails : QUEUE.viewDetails}
      </ButtonLink>
    </span>
  );
}
