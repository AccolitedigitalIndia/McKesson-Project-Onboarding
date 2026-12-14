import type { QueueCase, QueueStaffMember } from "@mckesson/api-types";
import { Alert, Button, Drawer, RadioList, SummaryText } from "@mckesson/ui";
import { useEffect, useState } from "react";
import { ACTIONS } from "../../content/queueCopy";

// Team Lead "Assign owner": a drawer, like every side task on the dashboard.

export function AssignOwnerDrawer({
  c,
  assignees,
  busy,
  error,
  onAssign,
  onClose,
}: {
  c: QueueCase | null;
  assignees: QueueStaffMember[];
  busy: boolean;
  /** Why the last save failed, when the drawer stayed open for another try. */
  error?: string | null;
  onAssign: (c: QueueCase, owner: QueueStaffMember) => void;
  onClose: () => void;
}) {
  // The choice lives here, above the form, so the drawer's pinned buttons can read it. It
  // belongs to one case, so another case starts from its own current owner.
  const [choice, setChoice] = useState<{ caseId: string; ownerId: string } | null>(null);
  // Closing the drawer (Cancel, Escape, the scrim or a save) discards the choice: reopening the
  // same case starts from its actual owner, not from an abandoned pick.
  useEffect(() => {
    if (c === null) setChoice(null);
  }, [c]);
  const ownerId = c && choice?.caseId === c.id ? choice.ownerId : (c?.owner?.id ?? "");
  // The server says who this case may be assigned to (`assigneeIds`); the drawer only shows
  // those people, with the open-case counts from the queue's assignee list.
  const candidates = c ? assignees.filter((a) => c.assigneeIds.includes(a.id)) : [];
  const owner = candidates.find((a) => a.id === ownerId);
  return (
    <Drawer
      open={c !== null}
      onClose={onClose}
      title={ACTIONS.assignTitle}
      description={c ? ACTIONS.assignBody(c.practice) : undefined}
      footer={
        c && (
          <>
            <Button
              className="flex-1"
              disabled={!owner || owner.id === c.owner?.id || busy}
              onClick={() => owner && onAssign(c, owner)}
            >
              {busy ? ACTIONS.working : ACTIONS.assignSave}
            </Button>
            <Button variant="secondary" className="flex-1" onClick={onClose}>
              {ACTIONS.assignCancel}
            </Button>
          </>
        )
      }
    >
      {c && error && (
        <div className="mb-4">
          <Alert type="error">{error}</Alert>
        </div>
      )}
      {c && candidates.length === 0 && <SummaryText>{ACTIONS.assignNone}</SummaryText>}
      {c && candidates.length > 0 && (
        <RadioList
          legend={ACTIONS.assignLegend}
          name="assign-owner"
          value={ownerId}
          onChange={(id) => setChoice({ caseId: c.id, ownerId: id })}
          divider={false}
          options={candidates.map((a) => ({
            value: a.id,
            label: `${a.name} · ${ACTIONS.assignOpenCases(a.openCases ?? 0)}`,
          }))}
        />
      )}
    </Drawer>
  );
}
