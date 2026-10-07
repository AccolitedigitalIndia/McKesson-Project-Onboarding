import { StatusIndicator, type StatusVariant } from "./StatusIndicator";

interface DetailRowProps {
  label: string;
  value: string;
  status?: StatusVariant;
  helperLabel?: string;
}

export function DetailRow({ label, value, status, helperLabel }: DetailRowProps) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <span className="text-text-secondary shrink-0 text-sm font-medium">{label}</span>
      <div className="ml-auto flex items-center gap-2">
        {status && <StatusIndicator status={status} />}
        <span className="text-text-primary text-sm">{value}</span>
        {helperLabel && (
          <span className="text-text-secondary text-xs uppercase tracking-wide">{helperLabel}</span>
        )}
      </div>
    </div>
  );
}
