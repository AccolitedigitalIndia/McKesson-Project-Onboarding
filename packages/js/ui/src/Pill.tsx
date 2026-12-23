// Author: Mehzabeen Malik
//
// Pill and Tag (Figma "UI – Dashboard" 2155:28488; styled from the Command Center prototype
// until the Figma pass). A Pill is a status chip: tone + icon + text, 40px round, 0.5px border.
// A Tag is a small 6px-corner label ("Reassigned", the role in the hero). Every value comes from
// the --pill-* / --tag-* tokens.

import type { ComponentType, ReactNode } from "react";
import { cx } from "./cx";
import type { IconProps } from "./icons";

export type PillTone = "blue" | "amber" | "red" | "teal" | "gray";

const TONES: Record<PillTone, { box: string; icon: string }> = {
  blue: { box: "bg-(--pill-blue-bg) border-(--pill-blue-border)", icon: "text-(--pill-blue-icon)" },
  amber: {
    box: "bg-(--pill-amber-bg) border-(--pill-amber-border)",
    icon: "text-(--pill-amber-icon)",
  },
  red: { box: "bg-(--pill-red-bg) border-(--pill-red-border)", icon: "text-(--pill-red-icon)" },
  teal: { box: "bg-(--pill-teal-bg) border-(--pill-teal-border)", icon: "text-(--pill-teal-icon)" },
  gray: { box: "bg-(--pill-gray-bg) border-(--pill-gray-border)", icon: "text-(--pill-gray-icon)" },
};

export interface PillProps {
  tone?: PillTone;
  icon?: ComponentType<IconProps>;
  children: ReactNode;
  className?: string;
}

export function Pill({ tone = "blue", icon: Icon, children, className }: PillProps) {
  const t = TONES[tone];
  return (
    <span
      data-tone={tone}
      className={cx(
        "rounded-(--pill-radius) text-(--pill-fg) inline-flex items-center gap-2 whitespace-nowrap border-[0.5px] px-2 py-1 text-xs font-medium leading-5",
        t.box,
        className,
      )}
    >
      {Icon && <Icon size={16} className={cx("shrink-0", t.icon)} />}
      {children}
    </span>
  );
}

export interface TagProps {
  /** "default": the filled Tag (DS 7542:5928): Gray · 10 with a 0.5px Off-Blue outline, Navy text.
   * "onDark": the inverted Tag, an Off-Blue outline and text on the blue hero. */
  variant?: "default" | "onDark";
  size?: "sm" | "md";
  children: ReactNode;
  className?: string;
}

export function Tag({ variant = "default", size = "md", children, className }: TagProps) {
  return (
    <span
      className={cx(
        "rounded-(--tag-radius) inline-flex items-center whitespace-nowrap border-[0.5px] font-medium",
        size === "sm" ? "px-1.5 text-[11px] leading-4" : "px-1.5 py-0.5 text-xs leading-4",
        variant === "onDark"
          ? "border-(--tag-on-dark-fg) text-(--tag-on-dark-fg)"
          : "border-(--tag-border) text-(--tag-fg) bg-(--tag-bg)",
        className,
      )}
    >
      {children}
    </span>
  );
}
