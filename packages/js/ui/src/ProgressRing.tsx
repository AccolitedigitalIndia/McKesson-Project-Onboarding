// Author: Mehzabeen Malik
//
// Progress indicators from the sign-in designs (Figma "CR - UI Sign In -
// Create Account").

import type { ReactNode } from "react";
import { PillIcon } from "./icons";

/**
 * Indeterminate progress ring (1:1650 at 48px, 1:2103 at 104px): a Blue · 10
 * track with a 60° Link Blue arc, ring width 15% of the radius, turning
 * continuously. Optional content (an icon) sits in the middle. Decorative: the
 * screen's text says what is happening.
 */
export function ProgressRing({ size = 48, children }: { size?: number; children?: ReactNode }) {
  const r = 50 - 7.5 / 2; // viewBox 100: outer radius 50, ring width 7.5
  const circumference = 2 * Math.PI * r;
  const arc = circumference / 6; // 60°
  return (
    <span
      aria-hidden="true"
      className="relative inline-flex shrink-0 items-center justify-center"
      style={{ width: size, height: size }}
    >
      <svg
        viewBox="0 0 100 100"
        width={size}
        height={size}
        className="absolute inset-0 animate-spin motion-reduce:animate-none"
      >
        <circle
          cx="50"
          cy="50"
          r={r}
          fill="none"
          strokeWidth="7.5"
          className="stroke-(--ring-track)"
        />
        <circle
          cx="50"
          cy="50"
          r={r}
          fill="none"
          strokeWidth="7.5"
          strokeDasharray={`${arc} ${circumference - arc}`}
          // Start the arc at about 10 o'clock, as drawn.
          transform="rotate(187 50 50)"
          className="stroke-(--ring-arc)"
        />
      </svg>
      {children}
    </span>
  );
}

/**
 * "Setting up your workspace…" (1:2102): the card on a grey backdrop, with the
 * ring around a pill icon (Material Symbols "pill"). For the moment after sign-in while the app
 * works out where the user goes.
 */
export function WorkspaceLoading({ title, body }: { title: string; body: string }) {
  return (
    <div className="bg-(--overlay-bg) fixed inset-0 flex items-center justify-center p-4">
      <div className="rounded-(--unauth-panel-radius) bg-surface-default flex w-full max-w-[608px] flex-col items-center gap-8 px-6 py-12 text-center sm:px-14">
        <ProgressRing size={104}>
          <span className="bg-(--ring-track) text-(--ring-arc) flex size-16 items-center justify-center rounded-full">
            <PillIcon size={24} />
          </span>
        </ProgressRing>
        <div className="flex flex-col gap-2">
          <h1 className="type-h4 text-content-brand">{title}</h1>
          <p role="status" className="type-body-m text-mck-navy-80">
            {body}
          </p>
        </div>
      </div>
    </div>
  );
}
