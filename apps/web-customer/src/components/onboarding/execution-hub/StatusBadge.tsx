import type { ActivationStageStatus } from "@lasso/api-types";

const STYLES: Record<ActivationStageStatus, string> = {
  pending: "bg-gray-100 text-gray-600",
  in_progress: "bg-blue-100 text-blue-700",
  complete: "bg-green-100 text-green-700",
  failed: "bg-red-100 text-red-700",
  blocked: "bg-blocked/20 text-blocked",
};

const LABELS: Record<ActivationStageStatus, string> = {
  pending: "Pending",
  in_progress: "In Progress",
  complete: "Complete",
  failed: "Failed",
  blocked: "Blocked",
};

interface StatusBadgeProps {
  status: ActivationStageStatus;
  labelOverride?: string;
}

export function StatusBadge({ status, labelOverride }: StatusBadgeProps) {
  return (
    <span
      className={[
        "rounded-full px-2.5 py-1 text-[10px] font-semibold uppercase",
        STYLES[status] ?? STYLES.pending,
      ].join(" ")}
    >
      {labelOverride ?? LABELS[status] ?? status}
    </span>
  );
}
