import type { RegulatoryVerificationRecord, ActivationStageStatus } from "@lasso/api-types";
import { SectionCard, SectionCardHeader } from "../../common/SectionCard";
import { StatusBadge } from "./StatusBadge";

interface HINRegulatoryTabProps {
  validationRecords: RegulatoryVerificationRecord[];
}

function verificationStatusToStage(
  status: RegulatoryVerificationRecord["status"] | undefined,
): ActivationStageStatus {
  if (!status) return "pending";
  if (status === "passed") return "complete";
  if (status === "failed") return "failed";
  if (status === "warning") return "blocked";
  return "pending";
}

export function HINRegulatoryTab({ validationRecords }: HINRegulatoryTabProps) {
  const hin = validationRecords.find((r) => r.type === "hin");
  const dea = validationRecords.find((r) => r.type === "dea");
  const npi = validationRecords.find((r) => r.type === "npi");
  const stateLicense = validationRecords.find((r) => r.type === "state_license");

  const rows = [
    {
      label: "HIN Number",
      status: hin?.status,
      identifier: hin?.identifier,
      note: !hin?.identifier
        ? "Once your HIN is available, GPO enrollment will be initiated."
        : undefined,
      forceStatus: !hin?.identifier ? ("blocked" as ActivationStageStatus) : undefined,
      badgeOverride: !hin?.identifier ? "Not Available Yet" : undefined,
    },
    { label: "DEA Registration", status: dea?.status, identifier: dea?.identifier },
    { label: "NPI", status: npi?.status, identifier: npi?.identifier },
    { label: "State License", status: stateLicense?.status, identifier: stateLicense?.identifier },
  ];

  return (
    <SectionCard>
      <SectionCardHeader title="HIN & Regulatory" />
      <div className="divide-border divide-y">
        {rows.map((row) => {
          const stageStatus = row.forceStatus ?? verificationStatusToStage(row.status);
          return (
            <div key={row.label} className="flex flex-col gap-1 px-6 py-4">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <span className="text-text-primary text-sm font-medium">{row.label}</span>
                  {row.identifier && (
                    <span className="text-text-secondary ml-2 text-xs">{row.identifier}</span>
                  )}
                </div>
                <StatusBadge status={stageStatus} labelOverride={row.badgeOverride} />
              </div>
              {row.note && <p className="text-text-secondary text-xs">{row.note}</p>}
            </div>
          );
        })}
      </div>
    </SectionCard>
  );
}
