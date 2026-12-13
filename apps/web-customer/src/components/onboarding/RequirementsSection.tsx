import type { RequirementsConfigItem } from "@mckesson/api-types";
import { SectionCard, SectionCardHeader, ToggleRow } from "../common";

interface RequirementsSectionProps {
  title: string;
  helperLabel?: string;
  items: RequirementsConfigItem[];
  pendingToggles: Record<string, boolean>;
  onToggle: (id: string, checked: boolean) => void;
}

export function RequirementsSection({
  title,
  helperLabel,
  items,
  pendingToggles,
  onToggle,
}: RequirementsSectionProps) {
  return (
    <SectionCard>
      <SectionCardHeader title={title} helperLabel={helperLabel} />
      <div className="px-6">
        {items.map((item, index) => (
          <div key={item.id}>
            <ToggleRow
              id={item.id}
              label={item.label}
              description={item.description}
              helperLabel={item.required ? "Required" : undefined}
              checked={pendingToggles[item.id] ?? item.preselected}
              onChange={(checked) => onToggle(item.id, checked)}
              disabled={item.required}
            />
            {index < items.length - 1 && <hr className="border-border" />}
          </div>
        ))}
      </div>
    </SectionCard>
  );
}
