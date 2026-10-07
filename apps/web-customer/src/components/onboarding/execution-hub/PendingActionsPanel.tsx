import { Banner, SectionCard, SectionCardHeader } from "../../common";
import { ActionItemRow, type ActionItemRowProps } from "./ActionItemRow";

interface PendingActionsPanelProps {
  items: ActionItemRowProps[];
}

export function PendingActionsPanel({ items }: PendingActionsPanelProps) {
  const pendingCount = items.filter((i) => i.status !== "completed").length;
  const allComplete = items.length > 0 && pendingCount === 0;

  return (
    <SectionCard>
      <SectionCardHeader
        title="Pending Actions"
        helperLabel={pendingCount > 0 ? `${pendingCount} remaining` : undefined}
      />
      {items.length === 0 || allComplete ? (
        <div className="p-6">
          <Banner
            variant="success"
            message="All actions complete. Your submission is under review."
          />
        </div>
      ) : (
        <div className="flex flex-col gap-3 p-6">
          {items.map((item) => (
            <ActionItemRow key={item.id} {...item} />
          ))}
        </div>
      )}
    </SectionCard>
  );
}
