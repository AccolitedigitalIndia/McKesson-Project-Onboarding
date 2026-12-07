// Author: Mehzabeen Malik
//
// Modal (Figma "UI - Sign In and Create Account", session expiry warning
// 2399:4878): a white card over the dimmed page (Navy at 40%). Every modal in the
// apps uses this, so its look lives in the --modal-* tokens (the scrim is --modal-scrim).
//
// Built on the native <dialog> opened with showModal(): the page behind is
// inert (no clicks, no screen-reader browsing), focus stays inside, and the
// browser puts focus back where it was when the modal closes. Escape and, if
// allowed, a click on the overlay ask the parent to close it (onClose); the
// parent owns `open`.

import { useEffect, useId, useRef, type MouseEvent, type ReactNode, type RefObject } from "react";
import { cx } from "./cx";

export interface ModalProps {
  open: boolean;
  /** Escape, or a click on the overlay when closeOnBackdropClick is set. */
  onClose: () => void;
  /** The heading (H4), which also names the dialog. */
  title: ReactNode;
  /** Text under the heading (M Regular), which also describes the dialog. */
  description?: ReactNode;
  /** "center" (default, as in the design) or "start" for forms. */
  align?: "center" | "start";
  /** Close on a click outside the card. Off by default. */
  closeOnBackdropClick?: boolean;
  /** Focus this when the modal opens (default: the first focusable element). */
  initialFocusRef?: RefObject<HTMLElement | null>;
  className?: string;
  children?: ReactNode;
}

function openDialog(dialog: HTMLDialogElement) {
  // Fallback for environments without showModal(): open it non-modally.
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
}

function closeDialog(dialog: HTMLDialogElement) {
  if (typeof dialog.close === "function") dialog.close();
  else dialog.removeAttribute("open");
}

export function Modal({
  open,
  onClose,
  title,
  description,
  align = "center",
  closeOnBackdropClick = false,
  initialFocusRef,
  className,
  children,
}: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      openDialog(dialog);
      initialFocusRef?.current?.focus();
    } else if (!open && dialog.open) {
      closeDialog(dialog);
    }
  }, [open, initialFocusRef]);

  // Close it if the component goes away while open.
  useEffect(() => {
    const dialog = ref.current;
    return () => {
      if (dialog?.open) closeDialog(dialog);
    };
  }, []);

  function onClick(event: MouseEvent<HTMLDialogElement>) {
    if (!closeOnBackdropClick || event.target !== event.currentTarget) return;
    // The overlay is the dialog's ::backdrop, so a click on it lands on the
    // dialog itself, outside the card's box.
    const box = event.currentTarget.getBoundingClientRect();
    const inside =
      event.clientX >= box.left &&
      event.clientX <= box.right &&
      event.clientY >= box.top &&
      event.clientY <= box.bottom;
    if (!inside) onClose();
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onCancel={(event) => {
        event.preventDefault(); // the parent decides whether it closes
        onClose();
      }}
      onClick={onClick}
      className={cx(
        "bg-(--modal-bg) text-(--modal-body) rounded-(--modal-radius) backdrop:bg-(--modal-scrim)",
        "max-w-(--modal-width) m-auto w-[calc(100%-2rem)] px-6 py-10",
        "sm:px-(--modal-padding-x) sm:py-(--modal-padding-y)",
        align === "center" ? "text-center" : "text-left",
        className,
      )}
    >
      {open && (
        <div
          className={cx(
            "gap-(--modal-gap) flex flex-col",
            align === "center" ? "items-center" : "items-stretch",
          )}
        >
          <div className="flex flex-col gap-2">
            <h2 id={titleId} className="type-h4 text-(--modal-title)">
              {title}
            </h2>
            {description && (
              <p id={descriptionId} className="type-body-m">
                {description}
              </p>
            )}
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}
