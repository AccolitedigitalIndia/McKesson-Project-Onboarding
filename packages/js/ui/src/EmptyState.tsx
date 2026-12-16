// Author: Mehzabeen Malik
//
// EmptyState: a white card with a title, a sentence and an optional action ("Your queue is
// empty", "No cases match the current filters"). Skeleton: a shimmering placeholder block for
// content that is loading. Values from the --empty-* and --skeleton-* tokens.

import type { CSSProperties, ReactNode } from "react";
import { cx } from "./cx";

export interface EmptyStateProps {
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ title, children, action, className }: EmptyStateProps) {
  return (
    <div
      className={cx(
        "bg-(--empty-bg) rounded-(--empty-radius) text-(--empty-body) p-8 text-center text-sm leading-[21px]",
        className,
      )}
    >
      <p className="text-(--empty-title) mb-1 text-base font-semibold">{title}</p>
      {children && <p>{children}</p>}
      {action && <div className="mt-3 flex justify-center">{action}</div>}
    </div>
  );
}

export interface SkeletonProps {
  className?: string;
  style?: CSSProperties;
  /** "light" for white surfaces (default), "onDark" for the blue hero. */
  tone?: "light" | "onDark";
}

export function Skeleton({ className, style, tone = "light" }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      style={style}
      className={cx(
        "animate-pulse rounded-lg",
        tone === "light"
          ? "bg-linear-to-r from-(--skeleton-from) via-(--skeleton-to) to-(--skeleton-from)"
          : "bg-white/15",
        className,
      )}
    />
  );
}
