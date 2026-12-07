// Author: Mehzabeen Malik
//
// Drawer: a sheet from the right edge (Figma "UI – Dashboard" Filters, 2237:39891: 372px white,
// an H4 title with a round 32px close button, 24px padding, buttons pinned to the bottom). Built like Modal on the native
// <dialog> with showModal(): the page behind is inert, focus stays inside and returns to where it
// was. Escape, the close button or a click on the scrim ask the parent to close it (onClose);
// the parent owns `open`. Values from the --drawer-* tokens.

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
  children?: ReactNode;
}

export function Drawer({
  open,
  onClose,
  title,
  description,
  footer,
  closeLabel = "Close",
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
    } else if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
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
        "w-(--drawer-width) rounded-l-(--drawer-radius) fixed inset-y-0 left-auto right-0 m-0 h-dvh max-h-none max-w-full p-0",
      )}
    >
      {open && (
        <div className="flex h-full flex-col">
          <div className="flex items-start justify-between gap-4 px-6 pb-10 pt-6">
            <div>
              <h2 id={titleId} className="m-0 text-2xl font-medium leading-8">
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
              className="border-(--icon-button-border) bg-(--icon-button-bg) text-(--icon-button-fg) hover:bg-(--icon-button-hover-bg) hover:text-(--icon-button-hover-fg) focus-visible:outline-(--link-focus-ring) mt-1 inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-full border transition-colors focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              <CloseGlyph />
            </button>
          </div>
          <div className="flex-1 overflow-auto px-6">{children}</div>
          {footer && <div className="flex items-center gap-3 px-6 pb-6 pt-4">{footer}</div>}
        </div>
      )}
    </dialog>
  );
}
