import { useLayoutEffect, useRef, type ReactNode } from "react";

interface TextWithTagProps {
  text: string;
  /** Follows the last word of the text, 4px after it. */
  tag?: ReactNode;
  /** Changes when the tag's width does (for example the number inside it). */
  tagKey?: string | number;
  /** The most lines the text and the tag may take together. */
  lines?: number;
}

/**
 * Text that stops at `lines` lines, with a tag on the same line as the last word. CSS cannot clamp
 * text and keep a trailing element, so a text that is too long is cut where it still fits with the
 * tag: it ends in an ellipsis, and the tag stays visible after it.
 *
 * Accessibility: the cut copy is only for the eye (`aria-hidden`); the full text is always in the
 * page as a visually hidden copy, so a screen reader reads "Awaiting credit decision", not
 * "Awaiting credit dec…". `title` is kept as the mouse hover tip.
 *
 * Cost: the text is measured only when it is first shown, when the box's width changes (batched
 * into one animation frame, so a window resize re-fits each cell once) and when web fonts finish
 * loading. The search for the cut point runs only when the full text does not fit; a text that
 * fits costs one measurement. jsdom has no layout, so the unit tests stub the box's size
 * (see textWithTag.test.tsx); real line-breaking is checked in the browser.
 */
export function TextWithTag({ text, tag, tagKey, lines = 2 }: TextWithTagProps) {
  const box = useRef<HTMLSpanElement>(null);
  const label = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const b = box.current;
    const l = label.current;
    if (!b || !l) return;
    const fit = () => {
      const lineHeight = parseFloat(getComputedStyle(b).lineHeight) || 16;
      const count = () => Math.round(b.getBoundingClientRect().height / lineHeight);
      // Write only what changed, so a text that already fits does not dirty the layout again.
      if (l.textContent !== text) l.textContent = text;
      if (count() <= lines) return;
      let lo = 0;
      let hi = text.length;
      while (lo < hi) {
        const mid = Math.ceil((lo + hi) / 2);
        l.textContent = `${text.slice(0, mid).trimEnd()}…`;
        if (count() <= lines) lo = mid;
        else hi = mid - 1;
      }
      l.textContent = lo > 0 ? `${text.slice(0, lo).trimEnd()}…` : "…";
    };
    fit();

    let cancelled = false;
    let frame = 0;
    // Many cells resize together (a window drag); fit them once per frame, not once per event.
    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (!cancelled) fit();
      });
    };
    // A web font that arrives late changes the glyph widths without changing the box's width.
    void document.fonts?.ready.then(() => {
      if (!cancelled) schedule();
    });

    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined") {
      let width = b.getBoundingClientRect().width;
      observer = new ResizeObserver(() => {
        const next = b.getBoundingClientRect().width;
        if (next === width) return;
        width = next;
        schedule();
      });
      observer.observe(b);
    }
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
      observer?.disconnect();
    };
  }, [text, lines, tagKey]);

  return (
    <span ref={box} className="relative block">
      <span className="sr-only">{text}</span>
      {/* Filled in by the effect above, which owns this node's text. */}
      <span ref={label} aria-hidden="true" title={text} />
      {tag && <span className="ml-1 inline-flex h-4 items-center align-top">{tag}</span>}
    </span>
  );
}
