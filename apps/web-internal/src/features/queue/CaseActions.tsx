import type { QueueCase } from "@mckesson/api-types";
import { ArrowForwardGlyph, Button, ButtonLink, IconButtonLink } from "@mckesson/ui";
import { ACTIONS, EXPANDED, QUEUE } from "../../content/queueCopy";
import type { QueueRole } from "./roles";

// What a role does with a case from the queue: "Start Onboarding" (done in place) and the link to
// the case. Assigning an owner lives in the Owner column. MDM has no action here: the workflow
// assigns MDM work to the designated person, so there is nothing to pick up.

export interface CaseActionHandlers {
  /** The role whose dashboard this is. Which actions a case offers is the server's decision
   * (`c.actions`), not this role's. */
  role: QueueRole;
  /** Sales / Account Manager: release a reviewed case to customer intake. */
  onRelease: (c: QueueCase) => void;
  busyId: string | null;
  /** Any action in flight: every action button waits, so no result is lost. */
  pending: boolean;
}

/** "Start Onboarding" (Figma "UI – Dashboard" list, 2305:53729) belongs to the Sales / Account
 * Manager only: on a case ready for them to release (`release` in `c.actions`, decided by the
 * server) it is a button that releases the case to customer intake.
 *
 * The Onboarding Specialist and the Onboarding Team Lead do not have it: onboarding starts by
 * itself once the opportunity reaches Secure VOC, so there is nothing for them to start. */
const releases = (c: QueueCase) => c.actions.includes("release");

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
  if (releases(c))
    return (
      <Button variant={variant} disabled={handlers.pending} onClick={() => handlers.onRelease(c)}>
        {busy ? ACTIONS.working : ACTIONS.startOnboarding}
      </Button>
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

/** At the row's end, in place of the arrow (Figma "Start Onboarding"): the action the server
 * offers the caller on this case, or null when there is none. A function, not a component: the
 * table makes room at the row's end only when this returns something, so a row with no action
 * keeps its arrow clear and clickable. */
export function rowCallToAction(c: QueueCase, handlers: CaseActionHandlers) {
  if (!releases(c)) return null;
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
