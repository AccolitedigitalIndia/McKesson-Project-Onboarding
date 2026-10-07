import type { ReactNode } from "react";

interface SectionCardProps {
  children: ReactNode;
}

interface SectionCardHeaderProps {
  title: string;
  action?: { label: string; onClick: () => void };
  helperLabel?: string;
}

export function SectionCard({ children }: SectionCardProps) {
  return (
    <div className="rounded-card border-border bg-surface overflow-hidden border">{children}</div>
  );
}

export function SectionCardHeader({ title, action, helperLabel }: SectionCardHeaderProps) {
  return (
    <div className="bg-surface-header flex items-center justify-between gap-4 px-6 py-4">
      <span className="text-text-primary text-base font-semibold">{title}</span>
      <div className="ml-auto flex shrink-0 items-center gap-4">
        {helperLabel && (
          <span className="text-text-secondary text-xs font-medium uppercase tracking-wide">
            {helperLabel}
          </span>
        )}
        {action && (
          <button
            type="button"
            onClick={action.onClick}
            className="text-primary hover:text-primary-hover text-sm font-medium transition-colors duration-150"
          >
            {action.label}
          </button>
        )}
      </div>
    </div>
  );
}
