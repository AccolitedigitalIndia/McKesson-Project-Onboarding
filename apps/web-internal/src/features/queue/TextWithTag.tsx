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
      l.textContent = text;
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
    if (typeof ResizeObserver === "undefined") return;
    let width = b.getBoundingClientRect().width;
    const observer = new ResizeObserver(() => {
      const next = b.getBoundingClientRect().width;
      if (next === width) return;
      width = next;
      fit();
    });
    observer.observe(b);
    return () => observer.disconnect();
  }, [text, lines, tagKey]);

  return (
    <span ref={box} className="block">
      {/* Filled in by the effect above, which owns this node's text. */}
      <span ref={label} title={text} />
      {tag && <span className="ml-1 inline-flex h-4 items-center align-top">{tag}</span>}
    </span>
  );
}
