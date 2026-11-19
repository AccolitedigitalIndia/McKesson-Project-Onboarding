import type { ReactNode } from "react";
import type { Account } from "../../lib/mockDashboardData";
import { ChevronUpIcon } from "./icons";
import { PriorityBadge, ProgressBar, SlaPill } from "./StatusBadges";

// Source: Figma expanded row "Frame 2147260073" (135:47538) — practice title,
// primary + secondary actions, five fact tiles and per-team progress bars.

interface AccountDetailProps {
  account: Account;
  onCollapse: () => void;
}

export function AccountDetail({ account, onCollapse }: AccountDetailProps) {
  return (
    <div className="flex flex-col gap-6 bg-tint-blue pt-3">
      <div className="px-3">
        <button
          type="button"
          onClick={onCollapse}
          aria-label={`Collapse ${account.practice}`}
          className="flex size-8 cursor-pointer items-center justify-center rounded-lg bg-white text-xs text-primary transition-colors duration-150 hover:bg-primary/10"
        >
          <ChevronUpIcon className="size-3.5" />
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4 px-5">
        <h3 className="text-[34px] font-medium leading-9 text-slate">{account.practice}</h3>
        <div className="flex flex-wrap items-center gap-4">
          <button
            type="button"
            className="h-10 cursor-pointer rounded-full bg-[#b6e2fa] px-[14px] text-xs font-medium leading-[21px] text-slate transition-colors duration-150 hover:bg-[#9fd6f5]"
          >
            {account.nextAction}
          </button>
          <button
            type="button"
            className="h-9 cursor-pointer rounded-full border border-primary bg-white px-3 text-xs font-medium text-primary transition-colors duration-150 hover:bg-primary/10"
          >
            View Full Details
          </button>
        </div>
      </div>

      <div className="grid gap-5 px-5 sm:grid-cols-2 lg:grid-cols-5">
        <Tile label="Field">
          <p className="text-2xl font-medium leading-[1.2] text-slate">{account.field}</p>
        </Tile>
        <Tile label="Top Blocker">
          <p className="text-2xl font-medium leading-[1.2] text-slate">
            {account.blockerTeam ?? "None"}
          </p>
        </Tile>
        <Tile label="SLA">
          <div>
            <SlaPill status={account.sla} />
          </div>
        </Tile>
        <Tile label="Priority">
          <div>
            <PriorityBadge priority={account.priority} />
          </div>
        </Tile>
        <div className="flex items-start gap-2 rounded-[12px] bg-white p-4">
          <div className="flex min-w-0 flex-1 flex-col gap-3">
            <p className="text-sm leading-[21px] text-[#4e4e4e]/75">Overall Progress</p>
            <p className="text-2xl font-medium leading-[1.2] text-slate">{account.progress}%</p>
          </div>
          <ProgressRing percent={account.progress} />
        </div>
      </div>

      <ul className="grid gap-6 bg-white px-5 py-6 sm:grid-cols-2 lg:grid-cols-5">
        {account.stages.map((stage) => (
          <li key={stage.label} className="flex flex-col gap-3">
            <div className="flex items-start justify-between gap-2 text-sm leading-[21px]">
              <span className="text-[#4e4e4e]/75">{stage.label}</span>
              <span className="text-slate">{stage.percent}%</span>
            </div>
            <ProgressBar percent={stage.percent} label={`${stage.label} progress`} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Tile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-[12px] bg-white p-4">
      <p className="text-sm leading-[21px] text-[#4e4e4e]/75">{label}</p>
      {children}
    </div>
  );
}

function ProgressRing({ percent }: { percent: number }) {
  const size = 62;
  const stroke = 6;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - Math.min(100, Math.max(0, percent)) / 100);
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="shrink-0">
      <circle
        cx={size / 2}
        cy={size / 2}
        r={radius}
        fill="none"
        stroke="rgba(0,169,155,0.1)"
        strokeWidth={stroke}
      />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={radius}
        fill="none"
        stroke="#00a99b"
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={circumference}
        strokeDashoffset={offset}
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
      />
    </svg>
  );
}
