import glowLeft from "../../assets/hero-glow-left.svg";
import glowTop from "../../assets/hero-glow-top.svg";
import chevronRight from "../../assets/chevron-right.svg";
import type { DashboardSummary, DashboardUser, SlaStatus, Team } from "../../lib/mockDashboardData";
import { ArrowRightIcon, ClockIcon, WarningTriangleIcon } from "./icons";

// Source: Figma frame 135:46833 — blue hero with welcome headline, four
// summary cards (My Queue / Needs Attention / Where Work Is Stuck / Pipeline
// Value) and the "what's causing delays" banner.

interface DashboardHeroProps {
  user: DashboardUser;
  summary: DashboardSummary;
  /** Pre-formatted date string; callers inject to keep the hero pure. */
  dateLabel: string;
  onFilterSla: (status: SlaStatus) => void;
  onFilterTeam: (team: Team) => void;
}

const CARD =
  "relative flex min-h-[234px] flex-col rounded-[20px] border-[0.25px] border-white/40 bg-white/[0.08] p-6";
const EYEBROW = "text-xs font-semibold uppercase leading-5 tracking-[1.5px] text-primary-light";

export function DashboardHero({
  user,
  summary,
  dateLabel,
  onFilterSla,
  onFilterTeam,
}: DashboardHeroProps) {
  return (
    <section aria-label="Command Center summary" className="relative overflow-hidden bg-[#005a8c]">
      <img
        src={glowTop}
        alt=""
        aria-hidden="true"
        className="pointer-events-none absolute -top-[200px] left-[1203px] hidden size-[400px] max-w-none scale-[1.909] lg:block"
      />
      <img
        src={glowLeft}
        alt=""
        aria-hidden="true"
        className="pointer-events-none absolute -left-[320px] top-[146px] hidden size-[800px] max-w-none scale-[1.909] lg:block"
      />

      <div className="relative mx-auto max-w-[1400px] px-6 pb-[88px] pt-10 lg:px-20">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex max-w-[640px] flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <h1 className="text-[34px] font-medium leading-9 text-white">
                Welcome, {user.name}
              </h1>
              <span className="rounded-md border-[0.5px] border-primary-light px-1.5 py-0.5 text-xs font-medium leading-5 text-primary-light">
                {user.role}
              </span>
            </div>
            <p className="text-base leading-6 text-primary-light">
              You&apos;re managing {summary.activeOnboardings} active onboardings.{" "}
              {summary.needAttention} need attention today.
            </p>
          </div>
          <p className="text-sm leading-[21px] text-[#eff2f4]">{dateLabel}</p>
        </div>

        <div className="mt-[44px] grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {/* My queue */}
          <div className={CARD}>
            <h2 className={EYEBROW}>My Queue</h2>
            <p className="mt-auto text-[65px] font-medium leading-[70px] text-[#b6e2fa]">
              {summary.activeOnboardings}+
            </p>
            <p className="mt-9 text-sm leading-[21px] text-primary-light">Assigned to me</p>
          </div>

          {/* Needs attention */}
          <div className={CARD}>
            <h2 className={EYEBROW}>Needs Attention</h2>
            <ul className="mt-6 flex flex-col gap-5">
              <AttentionRow
                tone="overdue"
                label={`${summary.overdue} Accounts At Overdue`}
                actionLabel="View overdue accounts"
                onClick={() => onFilterSla("overdue")}
              />
              <AttentionRow
                tone="at_risk"
                label={`${summary.atRisk} Accounts At Risk`}
                actionLabel="View at-risk accounts"
                onClick={() => onFilterSla("at_risk")}
              />
            </ul>
            <p className="mt-auto pt-6 text-sm leading-[21px] text-[#eff2f4]">
              {summary.onTrack} accounts on track
            </p>
          </div>

          {/* Where work is stuck */}
          <div className={CARD}>
            <h2 className={EYEBROW}>Where Work Is Stuck</h2>
            <ul className="mt-4 flex flex-col gap-2.5">
              {summary.stuckByTeam.map((row) => (
                <li key={row.team}>
                  <button
                    type="button"
                    onClick={() => onFilterTeam(row.team)}
                    aria-label={`${row.team}: ${row.atRisk} of ${row.total} at risk. Show accounts`}
                    className="-mx-1.5 flex w-[calc(100%+12px)] cursor-pointer items-center gap-3.5 rounded-md px-1.5 py-0.5 text-left transition-colors duration-150 hover:bg-white/10 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
                  >
                    <span className="w-11 shrink-0 text-sm leading-[21px] text-primary-light">
                      {row.team}
                    </span>
                    <span
                      aria-hidden="true"
                      className="relative h-1.5 w-[64px] shrink-0 rounded-full bg-white/20"
                    >
                      <span
                        className="absolute inset-y-0 left-0 rounded-full bg-white"
                        style={{ width: `${row.total === 0 ? 0 : (row.atRisk / row.total) * 100}%` }}
                      />
                    </span>
                    <span className="text-sm leading-[21px] text-primary-light">
                      <span className="font-semibold text-[#b6e2fa]">
                        {row.atRisk} of {row.total}
                      </span>{" "}
                      at risk
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="mt-auto pt-3 text-sm leading-[21px] text-primary-light">
              Assigned to me
            </p>
          </div>

          {/* Pipeline value */}
          <div className={CARD}>
            <h2 className={EYEBROW}>My Pipeline Value</h2>
            <p className="mt-auto whitespace-nowrap text-[65px] font-medium leading-[70px] text-primary-light">
              {summary.pipelineValue}
            </p>
            <p className="mt-9 text-sm leading-[21px] text-primary-light">
              Potential revenue in my queue
            </p>
          </div>
        </div>

        {/* Delay banner */}
        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-[20px] border-[0.25px] border-[rgba(188,220,240,0.54)] bg-white/[0.12] px-6 py-5">
          <p className="flex flex-wrap items-center gap-x-2 text-base leading-6 text-white">
            <span className="font-semibold">
              {summary.topDelay.team} causing current delays.
            </span>
            <span>
              {summary.topDelay.atRisk} of {summary.topDelay.total} accounts are at risk
            </span>
          </p>
          <button
            type="button"
            onClick={() => onFilterTeam(summary.topDelay.team)}
            className="flex cursor-pointer items-baseline gap-[5px] text-base font-medium leading-6 text-white hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
          >
            View Accounts
            <img src={chevronRight} alt="" aria-hidden="true" className="h-[9.6px] w-[5px]" />
          </button>
        </div>
      </div>
    </section>
  );
}

function AttentionRow({
  tone,
  label,
  actionLabel,
  onClick,
}: {
  tone: Exclude<SlaStatus, "on_track">;
  label: string;
  actionLabel: string;
  onClick: () => void;
}) {
  const overdue = tone === "overdue";
  return (
    <li className="flex items-center justify-between gap-3">
      <span
        className={`inline-flex items-center gap-2 whitespace-nowrap rounded-[40px] border-[0.5px] px-2 py-1 text-xs font-medium leading-5 text-slate ${
          overdue
            ? "border-[rgba(255,149,0,0.16)] bg-tint-orange"
            : "border-blocked/15 bg-tint-pink"
        }`}
      >
        {overdue ? (
          <ClockIcon className="size-4 text-[#ff9500]" />
        ) : (
          <WarningTriangleIcon className="size-4 text-blocked" />
        )}
        {label}
      </span>
      <button
        type="button"
        aria-label={actionLabel}
        onClick={onClick}
        className="flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-full border border-white text-sm text-white transition-colors duration-150 hover:bg-white/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
      >
        <ArrowRightIcon className="size-3.5" />
      </button>
    </li>
  );
}
