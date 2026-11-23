import { useId, type ComponentPropsWithRef, type ReactNode } from "react";
import { LINK_UNAVAILABLE, NEW_TAB } from "../../content/staffCopy";

// Controls styled like the sign-in screens (branded design 418:1712).

const BUTTON =
  "rounded-button text-slate focus-visible:ring-primary flex h-10 w-full items-center justify-center px-4 text-sm font-medium leading-6 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2";
const VARIANT = {
  primary: "bg-signin-cta hover:bg-signin-cta-hover",
  secondary: "border-signin-cta hover:bg-signin-bg border bg-white",
} as const;

export function Button({
  variant = "primary",
  className,
  ...props
}: ComponentPropsWithRef<"button"> & { variant?: keyof typeof VARIANT }) {
  return (
    <button
      type="button"
      {...props}
      className={`${BUTTON} ${VARIANT[variant]} cursor-pointer ${className ?? ""}`}
    />
  );
}

// External destination styled as a button. If McKesson has not supplied the
// URL yet (TBC), it renders as an unavailable button rather than a dead link.
export function ButtonLink({
  href,
  variant = "primary",
  children,
}: {
  href: string | undefined;
  variant?: keyof typeof VARIANT;
  children: ReactNode;
}) {
  const hintId = useId();
  if (!href) {
    return (
      <span className="flex w-full flex-col gap-1">
        <button
          type="button"
          aria-disabled="true"
          aria-describedby={hintId}
          className={`${BUTTON} ${VARIANT[variant]} cursor-not-allowed opacity-60`}
        >
          {children}
        </button>
        <span id={hintId} className="text-text-legal text-xs">
          {LINK_UNAVAILABLE}
        </span>
      </span>
    );
  }
  const external = /^(https:|mailto:)/i.test(href);
  return (
    <a
      href={href}
      {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      className={`${BUTTON} ${VARIANT[variant]}`}
    >
      {children}
      {external && <span className="sr-only"> {NEW_TAB}</span>}
    </a>
  );
}

export function TextLink({ href, children }: { href: string | undefined; children: ReactNode }) {
  const external = Boolean(href && /^(https:|mailto:)/i.test(href));
  return (
    <a
      href={href ?? "#"}
      {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      className="text-primary hover:text-primary-hover focus-visible:ring-primary rounded-sm font-medium underline focus-visible:outline-none focus-visible:ring-2"
    >
      {children}
      {external && <span className="sr-only"> {NEW_TAB}</span>}
    </a>
  );
}

export function TextButton(props: ComponentPropsWithRef<"button">) {
  return (
    <button
      type="button"
      {...props}
      className="text-primary hover:text-primary-hover focus-visible:ring-primary cursor-pointer rounded-sm text-sm font-medium leading-6 focus-visible:outline-none focus-visible:ring-2"
    />
  );
}

export function Spinner({ size = 40 }: { size?: number }) {
  return (
    <img
      src="/images/spinner.svg"
      alt=""
      aria-hidden="true"
      width={size}
      height={size}
      className="animate-spin motion-reduce:animate-none"
      style={{ width: size, height: size }}
    />
  );
}
