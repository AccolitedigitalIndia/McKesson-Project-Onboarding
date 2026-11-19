import type { ComponentType, SVGProps } from "react";
import { SLA_LABELS, type Priority, type SlaStatus } from "../../lib/mockDashboardData";
import { CheckCircleIcon, ClockIcon, WarningTriangleIcon } from "./icons";

// Source: Figma "SLA" (135:46852 / 135:46979), "Priority" (135:46972) and
// progress "Bar" (135:46975) components.

const SLA_STYLES: Record<
  SlaStatus,
  { Icon: ComponentType<SVGProps<SVGSVGElement>>; className: string; iconClassName: string }
> = {
  on_track: {
    Icon: CheckCircleIcon,
    className: "border-primary/25 bg-primary/[0.04]",
    iconClassName: "text-primary",
  },
  overdue: {
    Icon: ClockIcon,
    className: "border-[rgba(255,149,0,0.16)] bg-tint-orange",
    iconClassName: "text-[#ff9500]",
  },
  at_risk: {
    Icon: WarningTriangleIcon,
    className: "border-blocked/15 bg-tint-pink",
    iconClassName: "text-blocked",
  },
};

export function SlaPill({ status }: { status: SlaStatus }) {
  const { Icon, className, iconClassName } = SLA_STYLES[status];
  return (
    <span
      className={`inline-flex items-center gap-2 whitespace-nowrap rounded-[40px] border-[0.5px] px-2 py-1 text-xs font-medium leading-5 text-slate ${className}`}
    >
      <Icon className={`size-4 shrink-0 ${iconClassName}`} />
      {SLA_LABELS[status]}
    </span>
  );
}

const PRIORITY_STYLES: Record<Priority, string> = {
  Standard: "bg-[#eff2f4] border-[rgba(78,78,78,0.15)]",
  High: "bg-[rgba(255,149,0,0.12)] border-[rgba(255,149,0,0.3)]",
  Critical: "bg-[rgba(213,26,82,0.1)] border-[rgba(213,26,82,0.3)]",
};

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <span
      className={`inline-flex h-[29px] items-center justify-center whitespace-nowrap rounded-md border-[0.5px] px-2 text-xs font-medium tracking-[0.5px] text-slate ${PRIORITY_STYLES[priority]}`}
    >
      {priority}
    </span>
  );
}

export function ProgressBar({ percent, label }: { percent: number; label: string }) {
  const clamped = Math.min(100, Math.max(0, percent));
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={clamped}
      className="h-[6px] w-full overflow-hidden rounded-full bg-teal-accent/[0.08]"
    >
      <div className="h-full rounded-full bg-teal-accent" style={{ width: `${clamped}%` }} />
    </div>
  );
}
