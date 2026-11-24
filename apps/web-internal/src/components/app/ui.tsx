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

// Same component as web-customer's design-system ProgressRing (Figma 1:1650,
// 1:2103): a Blue · 10 track with a 60° Link Blue arc, turning continuously.
export function ProgressRing({ size = 48, children }: { size?: number; children?: ReactNode }) {
  const r = 50 - 7.5 / 2;
  const circumference = 2 * Math.PI * r;
  const arc = circumference / 6;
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
        <circle cx="50" cy="50" r={r} fill="none" strokeWidth="7.5" className="stroke-signin-bg" />
        <circle
          cx="50"
          cy="50"
          r={r}
          fill="none"
          strokeWidth="7.5"
          strokeDasharray={`${arc} ${circumference - arc}`}
          transform="rotate(187 50 50)"
          className="stroke-primary"
        />
      </svg>
      {children}
    </span>
  );
}

// "Setting up your workspace…" (Figma 1:2102), as in web-customer: the card on
// a grey backdrop with the ring around a capsules icon.
export function WorkspaceLoading({ title, body }: { title: string; body: string }) {
  return (
    <div className="bg-overlay fixed inset-0 flex items-center justify-center p-4">
      <div className="flex w-full max-w-[608px] flex-col items-center gap-8 rounded-[32px] bg-white px-6 py-12 text-center sm:px-14">
        <ProgressRing size={104}>
          <span className="bg-signin-bg flex size-16 items-center justify-center rounded-full">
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
          <h1 className="text-slate text-2xl font-medium leading-8">{title}</h1>
          <p role="status" className="text-slate-80 text-sm leading-6">
            {body}
          </p>
        </div>
      </div>
    </div>
  );
}
