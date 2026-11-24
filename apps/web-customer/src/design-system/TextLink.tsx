import { Link as RouterLink } from "@tanstack/react-router";
import type { ComponentProps, ReactNode } from "react";
import { NEW_TAB } from "../content/signinCopy";

// Figma "Link" (1:88), Link Blue · 100.
//   inline     — inside a sentence: inherits the text style, underlined
//                ("contact IT Support", the legal line).
//   standalone — on its own: 14/24 medium, underlined (footer links).
//   action     — 14/24 medium with the right arrow, no underline
//                (Figma Link, Icon=Right: "Forgot email").
export type TextLinkVariant = "inline" | "standalone" | "action";

const VARIANT: Record<TextLinkVariant, string> = {
  inline: "underline",
  standalone: "type-label-m underline",
  action: "type-label-m inline-flex items-center gap-1",
};

const BASE =
  "text-primary hover:text-primary-hover focus-visible:ring-primary rounded-sm focus-visible:outline-none focus-visible:ring-2";

type RouterTo = ComponentProps<typeof RouterLink>["to"];

type TextLinkProps = {
  variant?: TextLinkVariant;
  children: ReactNode;
} & (
  | {
      // In-app route: navigates without a page load.
      to: RouterTo;
      href?: never;
    }
  | {
      // An https:/mailto: URL (opens in a new tab) or a plain path. Unset
      // (a TBC URL from config) renders the text without a link.
      href: string | undefined;
      to?: never;
    }
);

function Arrow() {
  return (
    <img
      src="/images/icon-right-arrow.svg"
      alt=""
      aria-hidden="true"
      width={16}
      height={16}
      className="size-4 shrink-0"
    />
  );
}

export function TextLink({ variant = "standalone", children, ...target }: TextLinkProps) {
  const className = `${BASE} ${VARIANT[variant]}`;
  const arrow = variant === "action" ? <Arrow /> : null;

  if (target.to !== undefined) {
    return (
      <RouterLink to={target.to} className={className}>
        {children}
        {arrow}
      </RouterLink>
    );
  }
  if (!target.href) {
    return <span>{children}</span>;
  }
  const external = /^(https:|mailto:)/i.test(target.href);
  return (
    <a
      href={target.href}
      {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      className={className}
    >
      {children}
      {external && <span className="sr-only"> {NEW_TAB}</span>}
      {arrow}
    </a>
  );
}
