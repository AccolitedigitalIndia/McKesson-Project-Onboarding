import type { ComponentType } from "react";
import { Link } from "@tanstack/react-router";
import type { MetricCard, MetricCardIcon } from "../../lib/internal/mockDashboardData";

// Source: Figma frame 376:6391 "Intro Dashboard Card" (4 cards, w=270.5 h=199).
// Figma renders the cards with opacity-0 (toggled off in the preview); we show
// them visibly because they're the summary metrics the PoC demo depends on.
// The decorative Ellipse 667/668/669 glow overlays are omitted for the PoC.

interface DashboardCardsProps {
  cards: MetricCard[];
}

export function DashboardCards({ cards }: DashboardCardsProps) {
  return (
    // 4 columns @ 270.5px wide with ~29px gap in Figma (1169px row). On narrower
    // viewports the cards wrap to 2 columns then 1 — the hero absorbs reflow.
    <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((card) => (
        <MetricCardView key={card.id} card={card} />
      ))}
    </div>
  );
}

function MetricCardView({ card }: { card: MetricCard }) {
  const Icon = ICONS[card.icon];
  const isAlert = card.variant === "alert";

  // Alert variant uses a crimson fill (rgba(213,26,82,0.72)) with orange border
  // per Figma 1290:18043. Default variant is transparent with a faint cobalt
  // hairline; the navy hero shows through.
  const surfaceClass = isAlert
    ? "bg-[rgba(213,26,82,0.72)] border-[rgba(255,154,36,0.48)]"
    : "bg-[rgba(0,123,199,0.08)] border-[rgba(182,226,250,0.24)]";

  const body = (
    <div
      className={`flex h-[199px] flex-col gap-6 rounded-[20px] border-[0.5px] border-solid p-6 text-left ${surfaceClass} ${
        card.href ? "cursor-pointer transition-colors duration-150 hover:border-white/40" : ""
      }`}
    >
      {/* Eyebrow row: icon + label */}
      <div className="flex w-full items-center gap-2">
        <Icon />
        <p className="flex-1 text-xs font-normal uppercase leading-5 tracking-[1.4px] text-white">
          {card.eyebrow}
        </p>
      </div>

      {card.kind === "stat" ? (
        <div className="flex w-full flex-col gap-3">
          <p
            className={`text-3xl font-semibold leading-tight ${
              isAlert ? "text-white" : "text-[#b6e2fa]"
            }`}
          >
            {card.value}
          </p>
          <div className="flex flex-col gap-1">
            <p className="text-base font-semibold leading-tight text-white">{card.title}</p>
            <p className="text-sm font-normal leading-[21px] text-[#ecf5f8]">{card.subtitle}</p>
          </div>
        </div>
      ) : (
        <ul className="flex w-full flex-col gap-5">
          {card.items.map((item) => (
            <li key={item.label} className="flex items-center justify-between">
              <span className="text-sm font-normal leading-[21px] text-[#ecf5f8]">
                {item.label}
              </span>
              <span className="text-base font-semibold leading-tight text-[#b6e2fa]">
                {item.value}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );

  if (card.href) {
    return (
      <Link
        to={card.href}
        aria-label={card.kind === "stat" ? `${card.eyebrow}: ${card.title}` : card.eyebrow}
        className="focus-visible:ring-offset-slate block focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60 focus-visible:ring-offset-2"
      >
        {body}
      </Link>
    );
  }

  return body;
}

const ICONS: Record<MetricCardIcon, ComponentType> = {
  pipeline: PipelineIcon,
  warning: WarningIcon,
  workload: WorkloadIcon,
  revenue: RevenueIcon,
};

function PipelineIcon() {
  // Figma FA6  — network/funnel. PoC substitute: inline SVG funnel glyph.
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="#ecf5f8"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M3 4h18l-7 9v7l-4-2v-5z" />
    </svg>
  );
}

function WarningIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="#ecf5f8"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
  );
}

function WorkloadIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="#ecf5f8"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </svg>
  );
}

function RevenueIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="#ecf5f8"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <line x1="12" y1="1" x2="12" y2="23" />
      <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
    </svg>
  );
}
