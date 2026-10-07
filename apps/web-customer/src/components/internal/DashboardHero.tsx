import type { DashboardData } from "../../lib/internal/mockDashboardData";
import { DashboardCards } from "./DashboardCards";

// Source: Figma frame 376:5506 "Frame Top" — navy-gradient hero with welcome
// bar (376:6406), page title + metric cards (376:6392), and the AI Smart-Sort
// banner (450:7845). Background matches the InternalTopNav so the chrome + hero
// read as a continuous navy surface.

interface DashboardHeroProps {
  data: DashboardData;
  /** Pre-formatted date string; callers inject to keep the hero pure. */
  dateLabel: string;
}

export function DashboardHero({ data, dateLabel }: DashboardHeroProps) {
  return (
    <section
      aria-label="Command Center summary"
      className="relative overflow-hidden"
      style={{
        backgroundImage:
          "linear-gradient(90deg, rgba(0,123,199,0.08) 0%, rgba(0,123,199,0.08) 100%), linear-gradient(90deg, #143359 0%, #143359 100%)",
      }}
    >
      {/* Welcome bar — Figma 376:6406. Padding scales: xl matches the Figma 135px; smaller breakpoints fall back to 24/48px. */}
      <div className="flex items-center justify-between px-6 py-5 md:px-12 xl:px-[135px]">
        <div className="flex items-end gap-4">
          <div className="flex h-11 flex-col gap-[11px] text-white">
            <p className="text-[10px] font-normal uppercase leading-[1.2] tracking-[1.4px]">
              Command Center
            </p>
            <p className="text-base font-semibold leading-tight">Welcome, {data.user.name}</p>
          </div>
          <span className="rounded-2xl bg-[#007bc7] px-2 py-1 text-[8px] font-semibold uppercase tracking-[1.4px] text-white">
            {data.user.role}
          </span>
        </div>
        <p className="text-xs font-normal leading-[21px] text-white">{dateLabel}</p>
      </div>

      {/* Pipeline title + metric cards — Figma 376:6392 */}
      <div className="px-6 pb-8 pt-10 md:px-12 xl:px-[135px]">
        <h1 className="mb-8 text-[28px] font-semibold leading-tight text-white">
          {data.pageTitle}
        </h1>
        <DashboardCards cards={data.metrics} />
      </div>

      {/* AI Smart-Sort banner — Figma 450:7845 */}
      <div className="px-6 pb-10 md:px-12 xl:px-[135px]">
        <div className="inline-flex max-w-[720px] items-center gap-2 rounded-full border border-white/20 bg-white/5 px-4 py-2">
          <SparkleIcon />
          <p className="text-sm leading-tight text-white">{data.aiBanner}</p>
        </div>
      </div>
    </section>
  );
}

function SparkleIcon() {
  return (
    // Decorative — inside a non-interactive banner with accompanying text label.
    <svg
      aria-hidden="true"
      focusable="false"
      width="14"
      height="14"
      viewBox="0 0 12 12"
      fill="currentColor"
      className="text-cta shrink-0"
    >
      <path d="M6 0l1.09 3.91L11 5l-3.91 1.09L6 10l-1.09-3.91L1 5l3.91-1.09z" />
    </svg>
  );
}
