import { PrimaryButton, SecondaryButton, StatusIndicator } from "../../common";

type ActionStatus = "pending" | "completed" | "blocked";

export interface ActionItemRowProps {
  id: string;
  label: string;
  description?: string;
  dueDate?: string;
  status: ActionStatus;
  actionLabel?: string;
  onAction?: () => void;
}

const STATE_STYLES: Record<ActionStatus, { container: string; border: string }> = {
  pending: { container: "bg-surface", border: "border-border" },
  completed: { container: "bg-success-bg", border: "border-success" },
  blocked: { container: "bg-error-bg", border: "border-error" },
};

const STATUS_INDICATOR_MAP: Record<ActionStatus, "success" | "error" | "pending"> = {
  pending: "pending",
  completed: "success",
  blocked: "error",
};

export function ActionItemRow({
  label,
  description,
  dueDate,
  status,
  actionLabel,
  onAction,
}: ActionItemRowProps) {
  const { container, border } = STATE_STYLES[status];

  return (
    <div
      className={`${container} ${border} rounded-inner flex items-center justify-between gap-4 border px-6 py-4`}
    >
      {/* Left: label + description + due date */}
      <div className="flex flex-1 flex-col gap-1">
        <p className="text-text-primary text-sm font-semibold">{label}</p>
        {description && <p className="text-text-secondary text-xs">{description}</p>}
        {dueDate && (
          <div className="flex items-center gap-1.5">
            <CalendarIcon />
            <span className="text-text-secondary text-xs">{dueDate}</span>
          </div>
        )}
      </div>

      {/* Right: status indicator + CTA */}
      <div className="flex shrink-0 items-center gap-4">
        <StatusIndicator status={STATUS_INDICATOR_MAP[status]} label={status} />
        {status === "pending" && actionLabel && (
          <PrimaryButton onClick={onAction} disabled={!onAction}>
            {actionLabel}
          </PrimaryButton>
        )}
        {status === "blocked" && (
          <SecondaryButton onClick={onAction} disabled={!onAction}>
            Contact Support
          </SecondaryButton>
        )}
      </div>
    </div>
  );
}

function CalendarIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-text-secondary shrink-0"
    >
      <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
      <line x1="16" y1="2" x2="16" y2="6" />
      <line x1="8" y1="2" x2="8" y2="6" />
      <line x1="3" y1="10" x2="21" y2="10" />
    </svg>
  );
}
