// "Hand this section to a team member". Offered per section (Welcome and each wizard page), never per
// question, so the primary contact delegates a whole area of work at once.
// It suggests the person whose role usually owns the item, and never blocks the primary contact.

import { useRef, useState } from "react";
import { Button, Modal } from "@onboard/ui";
import { Choice, ChoiceGroup } from "./Choice";
import { usePlayground } from "../state";
import { LinkButton } from "./common";

export function AssignControl({
  itemId,
  role: suggested,
  label,
  variant = "link",
}: {
  itemId: string;
  role?: string;
  label: string;
  variant?: "link" | "button";
}) {
  const { s, role, assign, go } = usePlayground();
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState<string | null>(null);
  const first = useRef<HTMLButtonElement>(null);
  if (role !== "primary") return null;

  const current = s.contacts.find((c) => c.id === s.assignments[itemId]);
  const ordered = [...s.contacts].sort(
    (a, b) => Number(b.role === suggested) - Number(a.role === suggested),
  );
  const trigger = current ? `Assigned to ${current.name}. Change` : "Assign this section";

  return (
    <>
      {variant === "button" ? (
        <Button
          variant="secondary"
          className="self-start"
          onClick={() => {
            setPick(current?.id ?? null);
            setOpen(true);
          }}
        >
          {trigger}
          <span className="sr-only"> for {label}</span>
        </Button>
      ) : (
        <LinkButton
          onClick={() => {
            setPick(current?.id ?? null);
            setOpen(true);
          }}
        >
          {trigger}
          <span className="sr-only"> for {label}</span>
        </LinkButton>
      )}

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        align="start"
        title="Hand this section to a team member"
        description={`${label}. They will see only the sections you assign. You can still do it yourself.`}
        initialFocusRef={first}
        closeOnBackdropClick
      >
        <div className="flex flex-col gap-4">
          <ChoiceGroup
            name={`assign-${itemId}`}
            legend="Who should handle it?"
            hideLegend
            value={pick}
            onChange={setPick}
          >
            {ordered.map((c) => (
              <Choice
                key={c.id}
                value={c.id}
                title={c.name}
                tag={c.role === suggested ? "Usually handles this" : undefined}
                description={c.role}
              />
            ))}
          </ChoiceGroup>
          <LinkButton
            className="self-start"
            onClick={() => {
              setOpen(false);
              go({ name: "wizard", page: "team" });
            }}
          >
            Add a team member
          </LinkButton>
          <div className="flex flex-wrap gap-3">
            <Button
              ref={first}
              aria-disabled={!pick}
              onClick={() => {
                if (!pick) return;
                assign(itemId, pick);
                setOpen(false);
              }}
            >
              Assign
            </Button>
            {current && (
              <Button
                variant="secondary"
                onClick={() => {
                  assign(itemId, null);
                  setOpen(false);
                }}
              >
                Take it back
              </Button>
            )}
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
