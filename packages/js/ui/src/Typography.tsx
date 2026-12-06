// Author: Mehzabeen Malik
//
// Card heading and supporting text from the sign-in designs.

import { useEffect, useRef, type ReactNode } from "react";

/**
 * A screen's heading (Desktop/H4, Navy · 100). When the screen appears, focus
 * moves here so screen readers announce the new step (WCAG 2.4.3); a screen
 * that focuses a field first keeps that focus.
 */
export function Heading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!document.activeElement || document.activeElement === document.body) {
      ref.current?.focus();
    }
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1} className="type-h4 text-content-brand outline-none">
      {children}
    </h1>
  );
}

/** Supporting text under a heading (Shared Styles/M Regular, Navy · 80). */
export function Intro({ children }: { children: ReactNode }) {
  return <p className="type-body-m text-mck-navy-80">{children}</p>;
}

/**
 * Where a screen sits in a multi-step flow ("Step 1 of 3"), shown above its
 * Heading (Shared Styles/Eyebrow S, muted).
 */
export function StepLabel({ children }: { children: ReactNode }) {
  return <p className="type-eyebrow-s text-content-muted">{children}</p>;
}
