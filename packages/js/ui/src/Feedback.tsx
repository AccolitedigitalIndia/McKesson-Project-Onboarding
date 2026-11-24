// Author: Mehzabeen Malik
//
// Messages and separators from the sign-in designs (Figma "CR - UI Sign In -
// Create Account").

import type { ReactNode } from "react";
import { CircleExclamationIcon } from "./icons";

/**
 * Error banner (1:982 "alert"): Error Red · 10 panel, circle-exclamation icon,
 * an optional 12/16 semibold title, then 12/16 text. Announced as an alert.
 * Without a title the text sits next to the icon.
 */
export function Alert({
  id,
  title,
  children,
}: {
  id?: string;
  title?: string;
  children: ReactNode;
}) {
  const icon = (
    <span
      aria-hidden="true"
      className="text-(--alert-error-icon) flex size-4 shrink-0 items-center justify-center"
    >
      <CircleExclamationIcon className="size-[11.33px]" />
    </span>
  );
  return (
    <div
      id={id}
      role="alert"
      className="type-body-s rounded-(--alert-radius) bg-(--alert-error-bg) text-(--alert-fg) flex flex-col gap-3 px-5 py-4"
    >
      {title ? (
        <>
          <p className="flex items-center gap-1 font-semibold">
            {icon}
            {title}
          </p>
          <p>{children}</p>
        </>
      ) : (
        <p className="flex items-start gap-1">
          {icon}
          <span>{children}</span>
        </p>
      )}
    </div>
  );
}

/** A neutral update, announced politely ("We've sent a new code."). */
export function StatusMessage({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="type-body-m text-content-brand">
      {children}
    </p>
  );
}

/** Thin rule between sections of a card (1:2087: 0.5px, Navy · 20). */
export function Divider() {
  return <hr className="bg-(--unauth-divider) h-[0.5px] w-full rounded-[20px] border-0" />;
}
