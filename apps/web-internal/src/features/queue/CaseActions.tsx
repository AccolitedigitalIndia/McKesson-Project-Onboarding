import type { QueueCase } from "@mckesson/api-types";
import { ArrowForwardGlyph, ButtonLink, IconButtonLink } from "@mckesson/ui";
import { useParams } from "@tanstack/react-router";
import { ACTIONS, EXPANDED, QUEUE } from "../../content/queueCopy";

// What a role does with a case from the queue: the Sales / Account Manager's "Review & Release"
// and the link to the case. Assigning an owner lives in the Owner column. MDM has no action here:
// the workflow assigns MDM work to the designated person, so there is nothing to pick up.

/** "Review & Release" belongs to the Sales / Account Manager only: on a case ready for them to
 * release (`release` in `c.actions`, decided by the server) it opens the case, where they review
 * the information under Review & release and start the onboarding from there. Nothing is
 * released from the dashboard itself.
 *
 * The Onboarding Specialist and the Onboarding Team Lead do not have it: onboarding starts by
 * itself once the opportunity reaches Secure VOC, so there is nothing for them to start. */
const releases = (c: QueueCase) => c.actions.includes("release");

/** Where a case opens from the dashboard: in the role of the dashboard it is on, named in the
 * address, so the case page never has to guess it from where the person was last. */
function useCaseLink(c: QueueCase) {
  const { role } = useParams({ strict: false });
  return { to: "/internal/cases/$caseId", params: { caseId: c.id }, search: { role } } as const;
}

/** The main button for a case, if the caller has one (else null). */
export function PrimaryAction({ c, size = "sm" }: { c: QueueCase; size?: "sm" | "md" }) {
  return releases(c) ? <ReleaseLink c={c} size={size} /> : null;
}

function ReleaseLink({ c, size }: { c: QueueCase; size: "sm" | "md" }) {
  const link = useCaseLink(c);
  return (
    <ButtonLink variant={size === "sm" ? "tertiary" : "primary"} {...link}>
      {ACTIONS.reviewAndRelease}
    </ButtonLink>
  );
}

/** Last cell of a row: the arrow to the case. */
export function RowActions({ c }: { c: QueueCase }) {
  const link = useCaseLink(c);
  return (
    <span className="flex items-center justify-end">
      <IconButtonLink
        {...link}
        icon={ArrowForwardGlyph}
        label={QUEUE.open(c.practice, c.nextAction.label)}
      />
    </span>
  );
}

/** At the row's end, in place of the arrow: the action the server offers the caller on this
 * case, or null when there is none. A function, not a component: the table makes room at the
 * row's end only when this returns something, so a row with no action keeps its arrow clear and
 * clickable. */
export function rowCallToAction(c: QueueCase) {
  if (!releases(c)) return null;
  return <PrimaryAction c={c} />;
}

/** The link to the case: "View details" on a card, the small "View Full Details" in an open
 * row's heading (`label="full"`). A case the caller releases has "Review & Release" instead: it
 * opens the same page, so the two are never shown together. */
export function DetailsLink({ c, label = "short" }: { c: QueueCase; label?: "short" | "full" }) {
  const link = useCaseLink(c);
  const full = label === "full";
  if (releases(c)) return <PrimaryAction c={c} size={full ? "sm" : "md"} />;
  return (
    <ButtonLink variant="secondary" compact={full} {...link}>
      {full ? EXPANDED.viewFullDetails : QUEUE.viewDetails}
    </ButtonLink>
  );
}
