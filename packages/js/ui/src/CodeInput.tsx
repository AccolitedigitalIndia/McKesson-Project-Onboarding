// Author: Mehzabeen Malik

import { useEffect, useRef, type ClipboardEvent, type KeyboardEvent } from "react";
import { cx } from "./cx";

interface CodeInputProps {
  value: string; // 0..6 digits
  onChange: (value: string) => void;
  label: string;
  digitLabel: (n: number) => string;
  invalid?: boolean;
  describedBy?: string;
  // While submitting: boxes go read-only (not disabled) so focus is kept.
  busy?: boolean;
  disabled?: boolean;
  // Change this value to move focus back to the first box (e.g. after an error).
  focusToken?: number;
}

const LENGTH = 6;

// Six single-digit boxes (design system "One Time Password", 7407:2274: 56x72,
// 12px apart, 24/32 Medium digits). Borders as in Figma: gray-60, gray-100 on
// hover, 2px McKesson Blue while typing ("Active"), 1.5px red in the error
// state, gray-40 with navy-20 digits when disabled. Typing moves forward,
// Backspace moves back, and pasting (or the OS one-time-code autofill) fills
// every box at once.
export function CodeInput({
  value,
  onChange,
  label,
  digitLabel,
  invalid = false,
  describedBy,
  busy = false,
  disabled = false,
  focusToken = 0,
}: CodeInputProps) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);

  useEffect(() => {
    if (focusToken > 0) refs.current[0]?.focus();
  }, [focusToken]);
  const digits = Array.from({ length: LENGTH }, (_, i) => value[i] ?? "");

  function focus(index: number) {
    refs.current[Math.max(0, Math.min(LENGTH - 1, index))]?.focus();
  }

  // Writes digits starting at `index`, keeping the digits after them, so
  // correcting one box does not wipe the rest. (Each box selects its digit on
  // focus, so typing replaces it.) A paste or OS autofill fills from `index` on.
  function setFrom(index: number, input: string) {
    const clean = input.replace(/\D/g, "");
    if (!clean) return;
    const chars = digits.slice();
    for (let k = 0; k < clean.length && index + k < LENGTH; k++) {
      chars[index + k] = clean[k]!;
    }
    // Digits are stored contiguously: an empty box ends the value there.
    const firstEmpty = chars.indexOf("");
    onChange((firstEmpty === -1 ? chars : chars.slice(0, firstEmpty)).join(""));
    focus(Math.min(index + clean.length, LENGTH - 1));
  }

  function onKeyDown(index: number, e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace") {
      e.preventDefault();
      if (busy) return;
      // Remove just this digit (or the previous one from an empty box); the
      // digits after it shift left.
      const target = digits[index] ? index : index - 1;
      if (target < 0) return;
      onChange(value.slice(0, target) + value.slice(target + 1));
      focus(target);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      focus(index - 1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      focus(index + 1);
    }
  }

  function onPaste(index: number, e: ClipboardEvent<HTMLInputElement>) {
    e.preventDefault();
    if (!busy) setFrom(index, e.clipboardData.getData("text"));
  }

  return (
    <fieldset aria-describedby={describedBy} aria-busy={busy || undefined} disabled={disabled}>
      <legend className="sr-only">{label}</legend>
      <div className="flex justify-between gap-2 sm:gap-3">
        {digits.map((digit, i) => (
          <input
            key={i}
            ref={(el) => {
              refs.current[i] = el;
            }}
            value={digit}
            onChange={(e) => !busy && setFrom(i, e.target.value)}
            readOnly={busy}
            onKeyDown={(e) => onKeyDown(i, e)}
            onPaste={(e) => onPaste(i, e)}
            onFocus={(e) => e.target.select()}
            autoFocus={i === 0 && !disabled}
            inputMode="numeric"
            autoComplete={i === 0 ? "one-time-code" : "off"}
            // Allow a whole code to land in box 1 (autofill); setFrom spreads it.
            maxLength={i === 0 ? LENGTH : 1}
            aria-label={digitLabel(i + 1)}
            aria-invalid={invalid || undefined}
            className={cx(
              "text-heading-4 h-(--code-box-height) max-w-(--code-box-width) rounded-(--field-radius) bg-(--field-bg) w-full min-w-0 border text-center font-medium outline-none",
              // Thicker states add an inset ring to the 1px border, so the digit never shifts.
              invalid
                ? "border-(--field-border-error) inset-ring-[0.5px] inset-ring-(--field-border-error) text-(--code-box-fg)"
                : disabled
                  ? "border-(--code-box-border-disabled) text-(--field-fg-disabled) cursor-not-allowed"
                  : "border-(--field-border) text-(--code-box-fg) hover:border-(--field-border-hover) focus:border-(--field-border-focus) focus:hover:border-(--field-border-focus) focus:inset-ring focus:inset-ring-(--field-border-focus)",
            )}
          />
        ))}
      </div>
    </fieldset>
  );
}
