import { useEffect, useRef, type ReactNode } from "react";

// Card heading (Figma Desktop/H4: 24/32 medium, Navy · 100).
// When a screen appears, focus moves here so screen readers announce the new
// step (WCAG 2.4.3). Screens that focus a field first keep that focus.
export function Heading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!document.activeElement || document.activeElement === document.body) {
      ref.current?.focus();
    }
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1} className="text-navy-100 type-h4 outline-none">
      {children}
    </h1>
  );
}

// Supporting text under a heading (Shared Styles/M Regular, Navy · 80).
export function Intro({ children }: { children: ReactNode }) {
  return <p className="text-navy-80 type-body-m">{children}</p>;
}
