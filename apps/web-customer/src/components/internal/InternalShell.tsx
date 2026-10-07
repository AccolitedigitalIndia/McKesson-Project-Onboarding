import type { ReactNode } from "react";
import { InternalTopNav } from "./InternalTopNav";

// Source: Figma frame 376:5321 (Dashboard-0). The internal experience chrome
// is TopNav-only — no left sidebar (the earlier stub added one speculatively).
// Page-specific treatments (e.g. the Dashboard's navy hero) live in the page,
// not the shell, so other internal screens can diverge.

interface InternalShellProps {
  children: ReactNode;
}

export function InternalShell({ children }: InternalShellProps) {
  return (
    <div className="flex min-h-screen flex-col">
      <InternalTopNav />
      <main className="flex-1 overflow-y-auto">{children}</main>
    </div>
  );
}
