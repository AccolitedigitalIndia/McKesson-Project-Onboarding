// Author: Mehzabeen Malik
//
// Drawer: a sheet from the right edge (Figma "UI – Dashboard" Filters, 2237:39891: 372px white;
// size="wide" is the 607px sheet of "UI – case details", 239:49897),
// an H4 title with a round 32px close button, 24px padding, buttons pinned to the bottom). Built like Modal on the native
// <dialog> with showModal(): the page behind is inert, focus stays inside and returns to where it
// was. Escape, the close button or a click on the scrim ask the parent to close it (onClose);
// the parent owns `open`. While it is open the page behind does not scroll, and a drawer removed
// while open closes its dialog first, so the page is never left inert. Values from the
// --drawer-* tokens.

import { useEffect, useId, useRef, type MouseEvent, type ReactNode } from "react";
import { cx } from "./cx";
import { CloseGlyph } from "./glyphs";

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  /** A line under the title, e.g. "My Queue · 8 cases". */
  description?: ReactNode;
  /** Buttons pinned to the bottom. */
  footer?: ReactNode;
  closeLabel?: string;
  /** "wide" is the 607px sheet of the case details page; the default is the 372px filter sheet. */
  size?: DrawerSize;
  children?: ReactNode;
}

export type DrawerSize = "default" | "wide";

const WIDTH: Record<DrawerSize, string> = {
  default: "w-(--drawer-width)",
  wide: "w-(--drawer-width-wide)",
};

export function Drawer({
  open,
  onClose,
  title,
  description,
  footer,
  closeLabel = "Close",
  size = "default",
  children,
}: DrawerProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      // Focus starts on the title, not the close button (which would show its focus ring as the
      // drawer opens); the next Tab reaches the close button.
      dialog.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    } else if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);

  // Removed while open (the parent unmounts it): close the dialog, so focus goes back and the
  // page is usable again.
  useEffect(() => {
    const dialog = ref.current;
    return () => {
      if (dialog?.open && typeof dialog.close === "function") dialog.close();
    };
  }, []);

  // The page behind stays where it is while the drawer is open.
  useEffect(() => {
    if (!open) return;
    const root = document.documentElement;
    const before = root.style.overflow;
    root.style.overflow = "hidden";
    return () => {
      root.style.overflow = before;
    };
  }, [open]);

  function onClick(event: MouseEvent<HTMLDialogElement>) {
    if (event.target === event.currentTarget) onClose(); // the scrim is the dialog's ::backdrop
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={onClick}
      className={cx(
        "bg-(--drawer-bg) shadow-(--drawer-shadow) backdrop:bg-(--drawer-scrim) text-(--table-fg)",
        WIDTH[size],
        "rounded-l-(--drawer-radius) fixed inset-y-0 left-auto right-0 m-0 h-dvh max-h-none max-w-full p-0",
      )}
    >
      {open && (
        <div className="flex h-full flex-col">
          <div className="flex items-start justify-between gap-4 px-6 pb-10 pt-6">
            <div>
              <h2
                id={titleId}
                tabIndex={-1}
                data-autofocus
                className="m-0 text-2xl font-medium leading-8 outline-none"
              >
                {title}
              </h2>
              {description && (
                <p id={descriptionId} className="text-(--cc-muted-fg) mt-2 text-xs">
                  {description}
                </p>
              )}
            </div>
            <button
              type="button"
              aria-label={closeLabel}
              onClick={onClose}
              className="text-(--icon-button-fg) hover:bg-(--app-header-bell-bg) focus-visible:outline-(--link-focus-ring) -mr-1.5 mt-0.5 inline-flex size-9 shrink-0 cursor-pointer items-center justify-center rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              <CloseGlyph />
            </button>
          </div>
          <div className="-mt-1.5 flex-1 overflow-auto px-6 pt-1.5">{children}</div>
          {footer && <div className="flex items-center gap-3 px-6 pb-6 pt-4">{footer}</div>}
        </div>
      )}
    </dialog>
  );
}
