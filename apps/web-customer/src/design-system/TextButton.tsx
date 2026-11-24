import type { ButtonHTMLAttributes } from "react";

interface TextButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  // The right arrow of Figma Link (Icon=Right), as on "Resend".
  arrow?: boolean;
}

// A button that looks like a standalone link (Link Blue, 14/24 medium), for
// actions rather than navigation: "Use a different email", "Resend".
export function TextButton({ arrow = false, children, ...props }: TextButtonProps) {
  return (
    <button
      type="button"
      {...props}
      className="text-primary hover:text-primary-hover focus-visible:ring-primary type-label-m inline-flex cursor-pointer items-center gap-1 rounded-sm focus-visible:outline-none focus-visible:ring-2 disabled:cursor-not-allowed disabled:opacity-60 aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
    >
      {children}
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
    </button>
  );
}
