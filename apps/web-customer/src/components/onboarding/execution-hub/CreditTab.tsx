import { ActivationStageEnum, type ActivationStageItem } from "@lasso/api-types";
import { SectionCard, SectionCardHeader } from "../../common/SectionCard";
import { StatusBadge } from "./StatusBadge";

interface CreditTabProps {
  stages: ActivationStageItem[];
}

export function CreditTab({ stages }: CreditTabProps) {
  const brokerStage = stages.find((s) => s.id === ActivationStageEnum.enum.broker_checks);
  // Both sub-tasks belong to the single broker_checks pipeline stage (PoC only has stage-level granularity)
  const status = brokerStage?.status ?? "pending";

  const rows = [
    { label: "Credit Application", timeline: "5–7 business days" },
    { label: "ACH Authorization", timeline: "Upon approval" },
  ];

  return (
    <SectionCard>
      <SectionCardHeader title="Credit & Financial Setup" />
      <div className="divide-border divide-y">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between gap-4 px-6 py-4">
            <span className="text-text-primary text-sm font-medium">{row.label}</span>
            <div className="flex items-center gap-4">
              <StatusBadge status={status} />
              <span className="text-text-secondary text-xs">{row.timeline}</span>
            </div>
          </div>
        ))}
      </div>
    </SectionCard>
  );
}
