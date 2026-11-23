import type { ReactNode } from "react";
import { NEW_TAB } from "../../content/signinCopy";

interface SignInLinkProps {
  // In-app path ("/legal/...") or an external https:/mailto: URL from config.
  // Unset external URLs (TBC) still render as a link, to "#", until supplied.
  href: string | undefined;
  // The legal line inside the card uses regular weight (431:2128).
  weight?: "medium" | "regular";
  children: ReactNode;
}

// Branded design "Link" (418:1649): Link Blue, medium weight, underlined.
// Used for the legal line and the footer, where every item is a link.
// External links open in a new tab, and screen readers are told so.
export function SignInLink({ href, weight = "medium", children }: SignInLinkProps) {
  const target = href ?? "#";
  const external = /^(https:|mailto:)/i.test(target);
  return (
    <a
      href={target}
      {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      className={[
        "text-primary hover:text-primary-hover focus-visible:ring-primary rounded-sm underline focus-visible:outline-none focus-visible:ring-2",
        weight === "medium" ? "font-medium" : "",
      ].join(" ")}
    >
      {children}
      {external && <span className="sr-only"> {NEW_TAB}</span>}
    </a>
  );
}
