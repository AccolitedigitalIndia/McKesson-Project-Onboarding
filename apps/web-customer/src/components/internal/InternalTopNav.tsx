import { Link } from "@tanstack/react-router";

// Source: Figma frame 376:5322 (McKesson-UI-Design / Dashboard-0 header).
// Structurally close to the customer TopNav (U1.1) — same h-20 chrome, with
// horizontal padding scaled responsively (xl pins to the Figma 135px) —
// but visuals diverge: navy-gradient surface, white 16px semibold links, and a
// 48px alert pill + 48px avatar vs the customer's inline bell + 36px initials.
// Kept as a separate component to avoid loading U1.1's TopNav with variant
// branches; consolidation is a later design-system concern.

// Items with `to` render as TanStack <Link> (client-side nav + auth/query
// cache preserved). Items without render as aria-disabled <span>. Extend the
// `to` literal union when Reports/Resources routes land.
type NavItem = { label: string; to: "/internal/dashboard" } | { label: string; to?: undefined };

const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", to: "/internal/dashboard" },
  { label: "Reports" },
  { label: "Resources" },
];

export function InternalTopNav() {
  return (
    <header
      className="flex h-20 shrink-0 items-center justify-between border-b border-solid border-b-[rgba(182,226,250,0.24)] px-6 md:px-12 xl:px-[135px]"
      style={{
        backgroundImage:
          "linear-gradient(90deg, rgba(0,123,199,0.08) 0%, rgba(0,123,199,0.08) 100%), linear-gradient(90deg, #143359 0%, #143359 100%)",
      }}
    >
      {/* Left: logo + primary nav. gap-6 = 24px per Figma */}
      <div className="flex items-center gap-6">
        {/* TODO(assets): replace with mck_logo SVG (Figma I415:896;3029:616). */}
        <span className="text-sidebar-text text-base font-bold tracking-tight">McKesson</span>

        <nav aria-label="Primary navigation">
          <ul className="flex items-center gap-6">
            {NAV_ITEMS.map((item) => (
              <li key={item.label}>
                {item.to ? (
                  <Link
                    to={item.to}
                    activeProps={{ "aria-current": "page", className: "opacity-100" }}
                    className="text-sidebar-text text-base font-semibold leading-6 opacity-80 transition-opacity duration-150 hover:opacity-100"
                  >
                    {item.label}
                  </Link>
                ) : (
                  <span
                    aria-disabled="true"
                    title="Coming soon"
                    className="text-sidebar-text cursor-not-allowed text-base font-semibold leading-6 opacity-50"
                  >
                    {item.label}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </nav>
      </div>

      {/* Right: alert pill + avatar. gap-6 = 24px per Figma */}
      <div className="flex items-center gap-6">
        <button
          type="button"
          aria-label="Notifications"
          className="relative flex h-12 w-12 cursor-pointer items-center justify-center rounded-full bg-[rgba(236,245,248,0.16)] text-white transition-colors duration-150 hover:bg-[rgba(236,245,248,0.24)]"
        >
          <BellIcon />
          {/* Notification dot — Figma Ellipse 666, small cobalt circle */}
          <span
            aria-hidden="true"
            className="bg-primary absolute right-[14px] top-[12px] h-2 w-2 rounded-full ring-2 ring-[rgba(236,245,248,0.16)]"
          />
        </button>

        {/* TODO(data): replace initials placeholder with real user avatar from auth context. */}
        <button
          type="button"
          aria-label="User menu: Tiffany Ritz"
          className="rounded-badge bg-primary text-cta-text flex h-12 w-12 cursor-pointer select-none items-center justify-center text-base font-semibold"
        >
          TR
        </button>
      </div>
    </header>
  );
}

function BellIcon() {
  // H1: aria-hidden + focusable="false" — decorative SVG inside labelled button
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 0 1-3.46 0" />
    </svg>
  );
}
