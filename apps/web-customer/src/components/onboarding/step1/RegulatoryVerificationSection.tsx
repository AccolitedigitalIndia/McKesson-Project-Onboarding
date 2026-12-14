import type { RegulatoryVerificationRecord, StatusVariant } from "@mckesson/api-types";
import { DetailRow, SectionCard, SectionCardHeader } from "../../common";

interface RegulatoryVerificationSectionProps {
  records: RegulatoryVerificationRecord[];
  isLoading: boolean;
  isError: boolean;
}

const VERIFICATION_LABELS: Record<RegulatoryVerificationRecord["type"], string> = {
  dea: "DEA Number",
  npi: "NPI",
  state_license: "State Medical License",
  accreditation: "Accreditation",
  credit: "Credit Verification",
  gln: "GLN",
  hin: "HIN Status",
};

const STATUS_MAP: Record<RegulatoryVerificationRecord["status"], StatusVariant> = {
  passed: "success",
  warning: "warning",
  failed: "error",
  pending: "pending",
};

function VerificationRow({ record }: { record: RegulatoryVerificationRecord }) {
  const label = VERIFICATION_LABELS[record.type];
  const isHinWarning = record.type === "hin" && record.status === "warning";

  if (isHinWarning) {
    return (
      <div>
        <DetailRow label={label} value="NOT FOUND in HIN database" status="warning" />
        {(record.details || (record.issues?.length ?? 0) > 0) && (
          <div className="pb-3">
            {record.details && <p className="text-text-hint text-sm">{record.details}</p>}
            {(record.issues ?? []).map((issue, i) => (
              <span
                key={i}
                className="text-slate mt-1 block rounded-[4px] bg-[#EBE9E3] px-[10px] py-1 text-xs"
              >
                {issue}
              </span>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <DetailRow label={label} value={record.identifier ?? "—"} status={STATUS_MAP[record.status]} />
  );
}

function SkeletonRow() {
  return (
    <div className="flex items-center justify-between py-3">
      <div className="flex flex-col gap-2">
        <div className="h-3.5 w-32 animate-pulse rounded bg-gray-200" />
        <div className="h-3 w-24 animate-pulse rounded bg-gray-100" />
      </div>
      <div className="h-5 w-5 animate-pulse rounded-full bg-gray-200" />
    </div>
  );
}

export function RegulatoryVerificationSection({
  records,
  isLoading,
  isError,
}: RegulatoryVerificationSectionProps) {
  return (
    <SectionCard>
      <SectionCardHeader
        title="Regulatory Verification"
        action={{ label: "Edit", onClick: () => console.log("edit regulatory") }}
      />
      <div className="divide-border-light divide-y px-5">
        {isLoading ? (
          <>
            <SkeletonRow />
            <SkeletonRow />
            <SkeletonRow />
          </>
        ) : isError ? (
          <p className="py-4 text-sm text-red-600">
            Unable to load verification records. Please try again.
          </p>
        ) : records.length === 0 ? (
          <p className="py-4 text-sm text-gray-500">No verification records available.</p>
        ) : (
          records.map((record) => <VerificationRow key={record.id} record={record} />)
        )}
      </div>
    </SectionCard>
  );
}
