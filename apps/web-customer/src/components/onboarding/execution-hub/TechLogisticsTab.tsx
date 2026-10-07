import { ActivationStageEnum, type ActivationStageItem } from "@lasso/api-types";
import { SectionCard, SectionCardHeader } from "../../common/SectionCard";
import { StatusBadge } from "./StatusBadge";

interface TechLogisticsTabProps {
  stages: ActivationStageItem[];
}

export function TechLogisticsTab({ stages }: TechLogisticsTabProps) {
  const provisioning = stages.find((s) => s.id === ActivationStageEnum.enum.account_provisioning);
  const activated = stages.find((s) => s.id === ActivationStageEnum.enum.activated);

  const rows = [
    {
      label: "System Setup",
      status: provisioning?.status ?? "pending",
      timeline: "3–5 business days",
    },
    {
      label: "Account Activation",
      status: activated?.status ?? "pending",
      timeline: "Upon provisioning",
    },
    { label: "Go-Live Checklist", status: "pending" as const, timeline: "Final step" },
  ];

  return (
    <SectionCard>
      <SectionCardHeader title="Tech & Logistics" />
      <div className="divide-border divide-y">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between gap-4 px-6 py-4">
            <span className="text-text-primary text-sm font-medium">{row.label}</span>
            <div className="flex items-center gap-4">
              <StatusBadge status={row.status} />
              <span className="text-text-secondary text-xs">{row.timeline}</span>
            </div>
          </div>
        ))}
      </div>
    </SectionCard>
  );
}
