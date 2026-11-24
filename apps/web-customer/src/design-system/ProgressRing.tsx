import type { ReactNode } from "react";

// Indeterminate progress ring (Figma 1:1650 at 48px, 1:2103 at 104px): a
// Blue · 10 track with a 60° Link Blue arc, ring width 15% of the radius,
// turning continuously. Optional content (an icon) sits in the middle.
// Decorative: the screen's text says what is happening.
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
        <circle cx="50" cy="50" r={r} fill="none" strokeWidth="7.5" className="stroke-blue-10" />
        <circle
          cx="50"
          cy="50"
          r={r}
          fill="none"
          strokeWidth="7.5"
          strokeDasharray={`${arc} ${circumference - arc}`}
          // Start the arc at about 10 o'clock, as drawn.
          transform="rotate(187 50 50)"
          className="stroke-link-blue-100"
        />
      </svg>
      {children}
    </span>
  );
}

// "Setting up your workspace…" (Figma 1:2102): the card on a grey backdrop,
// with the ring around a capsules icon. Used while the app works out where a
// signed-in user should go.
export function WorkspaceLoading({ title, body }: { title: string; body: string }) {
  return (
    <div className="bg-overlay fixed inset-0 flex items-center justify-center p-4">
      <div className="rounded-panel flex w-full max-w-[608px] flex-col items-center gap-8 bg-white px-6 py-12 text-center sm:px-14">
        <ProgressRing size={104}>
          <span className="bg-blue-10 flex size-16 items-center justify-center rounded-full">
            <img
              src="/images/icon-capsules.svg"
              alt=""
              width={19.29}
              height={15.04}
              className="h-[15.04px] w-[19.29px]"
            />
          </span>
        </ProgressRing>
        <div className="flex flex-col gap-2">
          <h1 className="text-navy-100 type-h4">{title}</h1>
          <p role="status" className="text-navy-80 type-body-m">
            {body}
          </p>
        </div>
      </div>
    </div>
  );
}
