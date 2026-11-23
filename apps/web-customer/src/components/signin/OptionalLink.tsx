import type { ReactNode } from "react";
import { NEW_TAB } from "../../content/signinCopy";

interface OptionalLinkProps {
  // External URL from configuration. Unset (TBC) renders the label as text.
  href: string | undefined;
  underline?: boolean;
  arrow?: boolean;
  children: ReactNode;
}

// Branded design "Link" component (418:1649): Link Blue, medium weight.
export function OptionalLink({
  href,
  underline = false,
  arrow = false,
  children,
}: OptionalLinkProps) {
  const content = (
    <>
      {children}
      <span className="sr-only"> {NEW_TAB}</span>
      {arrow && (
        <img
          src="/images/icon-right-arrow.svg"
          alt=""
          aria-hidden="true"
          width={16}
          height={16}
          className="size-4 shrink-0"
        />
      )}
    </>
  );
  if (!href) {
    return <span className="inline-flex items-center gap-1">{children}</span>;
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={[
        "text-primary hover:text-primary-hover focus-visible:ring-primary inline-flex items-center gap-1 rounded-sm font-medium focus-visible:outline-none focus-visible:ring-2",
        underline ? "underline" : "",
      ].join(" ")}
    >
      {content}
    </a>
  );
}
