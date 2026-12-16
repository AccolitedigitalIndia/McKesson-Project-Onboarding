// Author: Mehzabeen Malik
//
// Toggletip: an info button whose short note shows when the pointer rests on the button, and
// also when it is clicked or tapped (so it works by touch and keyboard). The note sits in a live
// region next to the button, so screen readers read it when it opens; Escape, a second click or
// a click elsewhere closes it. The note stays open while the pointer is over it (WCAG 1.4.13: content
// that shows on hover must be hoverable, dismissible and persistent); it closes a moment after the
// pointer leaves both the button and the note, so crossing the gap between them does not close it. It is placed with `position: fixed` from the button's position,
// so a scrolling table cannot clip it: under the button, left edge on the button's left edge (or
// right edge on its right edge when there is no room to the right), or above the button when
// there is no room under it and there is room above. White with a Light Blue 0.5px stroke on
// light backgrounds, McKesson Blue (logo blue, #005A8C) with a White · 40% stroke on dark ones
// (`tone="onDark"`); 12px padding, 12px corners. Values from the --toggletip-* tokens. Also used for the "+2" more-issues button.

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import { cx } from "./cx";
import { InfoGlyph } from "./glyphs";

export interface ToggletipProps {
  /** The note. Plain text; line breaks are kept. */
  text: string;
  /** The button's name, e.g. "More information" or, with a "+2" face, "2 more issues". */
  label?: string;
  /** The button's face. Default: the info icon. */
  children?: ReactNode;
  /** "default" for white surfaces, "onDark" for the blue hero. */
  tone?: "default" | "onDark";
  className?: string;
}

const CLOSE_DELAY_MS = 200; // how long the pointer may be away from the button and the note
const GAP = 8; // between the button and the note, and between the note and the viewport's edge

/** Where the note goes (viewport coordinates): its left edge on the button's left edge, or its
 * right edge on the button's right edge when it would run past the viewport's right side, and
 * always kept inside the viewport's sides; under the button, or above it when it would run past
 * the bottom and fits above. With room in neither place it stays under, where the page can still
 * be scrolled to. */
export function placeToggletip(
  button: { top: number; bottom: number; left: number; width: number },
  note: { width: number; height: number },
  viewport: { width: number; height: number },
): { top: number; left: number } {
  const maxLeft = viewport.width - note.width - GAP;
  const preferred = button.left <= maxLeft ? button.left : button.left + button.width - note.width;
  const left = Math.max(GAP, Math.min(preferred, maxLeft));
  const below = button.bottom + GAP;
  const above = button.top - GAP - note.height;
  const overflows = below + note.height > viewport.height - GAP;
  return { top: overflows && above >= GAP ? above : below, left };
}

export function Toggletip({
  text,
  label = "More information",
  children,
  tone = "default",
  className,
}: ToggletipProps) {
  const [pinned, setPinned] = useState(false);
  const [hovered, setHovered] = useState(false);
  const open = pinned || hovered;
  const closeTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const cancelClose = () => clearTimeout(closeTimer.current);
  const setOpen = (v: boolean) => {
    cancelClose();
    setPinned(v);
    if (!v) setHovered(false);
  };
  // Only a mouse "hovers"; a tap also fires pointer events and must not stick the note open.
  const hoverIn = (e: ReactPointerEvent) => {
    if (e.pointerType !== "mouse") return;
    cancelClose();
    setHovered(true);
  };
  const hoverOut = (e: ReactPointerEvent) => {
    if (e.pointerType !== "mouse") return;
    cancelClose();
    closeTimer.current = setTimeout(() => setHovered(false), CLOSE_DELAY_MS);
  };
  useEffect(() => cancelClose, []);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const note = useRef<HTMLSpanElement>(null);
  const id = useId();

  useLayoutEffect(() => {
    if (!open || !button.current) return;
    // The note is already in the page (hidden until placed), so its real size is known.
    setPos(
      placeToggletip(
        button.current.getBoundingClientRect(),
        { width: note.current?.offsetWidth ?? 280, height: note.current?.offsetHeight ?? 0 },
        { width: window.innerWidth, height: window.innerHeight },
      ),
    );
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    const onPointer = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!button.current?.contains(t) && !note.current?.contains(t)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  return (
    <span className={cx("relative inline-flex", className)}>
      <button
        ref={button}
        type="button"
        aria-label={label}
        // What the button's own state is: pressed open, not just hovered (the note is announced
        // by the live region below either way).
        aria-expanded={pinned}
        onClick={() => setPinned((v) => !v)}
        onPointerEnter={hoverIn}
        onPointerLeave={hoverOut}
        className={cx(
          "inline-flex cursor-pointer items-center justify-center rounded-full",
          "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-2",
          tone === "onDark"
            ? "text-(--hero-muted-fg) focus-visible:outline-white"
            : "text-(--icon-button-fg) focus-visible:outline-(--link-focus-ring)",
        )}
      >
        {children ?? <InfoGlyph />}
      </button>
      {/* The live region is always there (so the note is announced when it opens) and has a
          real box; the visible note sits beside it, hidden from assistive tech. */}
      <span role="status" className="sr-only">
        {open ? text : ""}
      </span>
      {open && (
        <span
          ref={note}
          id={id}
          aria-hidden="true"
          onPointerEnter={hoverIn}
          onPointerLeave={hoverOut}
          style={pos ? { top: pos.top, left: pos.left } : { visibility: "hidden" }}
          className={cx(
            "rounded-(--toggletip-radius) w-(--toggletip-width) fixed z-50 whitespace-pre-line border-[0.5px] p-3 text-left text-xs font-normal normal-case leading-[18px] tracking-normal shadow-lg",
            tone === "onDark"
              ? "bg-(--toggletip-dark-bg) text-(--toggletip-dark-fg) border-(--toggletip-dark-border)"
              : "bg-(--toggletip-bg) text-(--toggletip-fg) border-(--toggletip-border)",
          )}
        >
          {text}
        </span>
      )}
    </span>
  );
}
