// Author: Mehzabeen Malik
//
// Small controls for work queues (Figma "UI – Dashboard"):
//   IconButton        28px round outlined icon button (white outline on the hero), the row's
//                     expand toggle (DS List Dropdown, 7519:1913) and the 32px More button
//   SearchField       Search (DS 7503:1520): 44px, 24px corners, the 16/search glyph; a 1.5px
//                     Navy border while typing and a Link Blue clear button once filled
//   SegmentedControl  Filter Tabs (DS 519:8466; Table / Cards; All Notifications / Unread): a white
//                     track, the selected item filled Link Blue
// Focus is a 1px Navy ring and hover a Blue · 5 background on these controls (the design system's
// 2026 update); the round icon button keeps its navy fill on hover.
//   FilterChip        an applied filter that removes itself when clicked
// "Filter By" is the secondary Button with the 16/filter glyph (`<Button icon={FilterGlyph}>`).
// Values from the --icon-button-*, --search-* and --segmented-* tokens.

import { createLink } from "@tanstack/react-router";
import { useState, type ComponentPropsWithRef, type ComponentType, type ReactNode } from "react";
import { cx } from "./cx";
import { CloseGlyph, SearchGlyph } from "./glyphs";
import { type IconProps } from "./icons";

const FOCUS =
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-2 focus-visible:outline-(--control-focus-ring)";

export interface IconButtonProps extends Omit<ComponentPropsWithRef<"button">, "children"> {
  icon: ComponentType<IconProps>;
  /** Required: the button has no visible text. */
  label: string;
  /** "round" (default) outlined 28px, "square" the row toggle (Blue · 10, 8px corners),
   * "squareLight" the same toggle on an open row (no container until hover, then white),
   * "more" the 32px round More button (white, Link Blue outline),
   * "onDark" white outline on the hero. */
  shape?: "round" | "square" | "squareLight" | "more" | "onDark";
}

export function IconButton({
  icon: Icon,
  label,
  shape = "round",
  className,
  type = "button",
  ...rest
}: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={rest.title ?? label}
      className={cx(
        "inline-flex shrink-0 cursor-pointer items-center justify-center transition-colors disabled:cursor-not-allowed disabled:opacity-35",
        FOCUS,
        shape === "square" &&
          "size-(--icon-button-square-size) hover:bg-(--icon-button-square-bg) text-(--icon-button-fg) rounded-lg",
        shape === "squareLight" &&
          "size-(--icon-button-square-size) hover:bg-(--table-expanded-toggle-bg) text-(--icon-button-fg) rounded-lg",
        "size-(--icon-button-square-size) border-(--icon-button-border) bg-(--icon-button-bg) text-(--icon-button-fg) not-disabled:hover:bg-(--icon-button-hover-bg) not-disabled:hover:text-(--icon-button-hover-fg) not-disabled:hover:border-(--icon-button-hover-bg) rounded-full border",
        shape === "round" &&
          "size-(--icon-button-size) border-(--icon-button-border) bg-(--icon-button-bg) text-(--icon-button-fg) not-disabled:hover:bg-(--icon-button-hover-bg) not-disabled:hover:text-(--icon-button-hover-fg) not-disabled:hover:border-(--icon-button-hover-bg) rounded-full border",
        shape === "onDark" &&
          "size-(--icon-button-size) rounded-full border border-white bg-transparent text-white hover:bg-white/15 focus-visible:outline-white",
        className,
      )}
      {...rest}
    >
      <Icon />
    </button>
  );
}

export interface IconButtonAnchorProps extends Omit<ComponentPropsWithRef<"a">, "children"> {
  icon: ComponentType<IconProps>;
  label: string;
  /** The icon's size in px, for an icon drawn on a larger grid (a 24px Material icon at 16). */
  iconSize?: number;
}

/** The round IconButton as a link (e.g. "open this case"). */
export function IconButtonAnchor({
  icon: Icon,
  label,
  iconSize,
  className,
  ...rest
}: IconButtonAnchorProps) {
  return (
    <a
      aria-label={label}
      title={rest.title ?? label}
      className={cx(
        "size-(--icon-button-size) border-(--icon-button-border) bg-(--icon-button-bg) text-(--icon-button-fg) hover:bg-(--icon-button-hover-bg) hover:text-(--icon-button-hover-fg) hover:border-(--icon-button-hover-bg) inline-flex shrink-0 items-center justify-center rounded-full border transition-colors",
        FOCUS,
        className,
      )}
      {...rest}
    >
      {iconSize ? <Icon size={iconSize} /> : <Icon />}
    </a>
  );
}

/** A TanStack Router link styled as the round IconButton: `<IconButtonLink to=… />`. */
export const IconButtonLink = createLink(IconButtonAnchor);

/** A table row's title link: navy, semibold, Link Blue and underlined on hover. */
export function RowLinkAnchor({ className, ...rest }: ComponentPropsWithRef<"a">) {
  return (
    <a
      className={cx(
        "text-(--table-fg) hover:text-(--color-content-link) rounded-sm text-left font-semibold hover:underline",
        FOCUS,
        className,
      )}
      {...rest}
    />
  );
}

export const RowLink = createLink(RowLinkAnchor);

export interface SearchFieldProps extends Omit<ComponentPropsWithRef<"input">, "type"> {
  /** The field's name for screen readers (it has no visible label). */
  label: string;
  /** Shows a clear (x) button while the field has text, and calls this when it is pressed. */
  onClear?: () => void;
  /** The clear button's name for screen readers. */
  clearLabel?: string;
}

/**
 * Search field (design system "Search", 7110:5364). Four states:
 *   Default  a hairline Light Blue · 40 border, the placeholder in Navy · 80;
 *   Filled   the same border once there is text, in Navy · 100, with a clear (x) at the end;
 *   Active   the field is being used (clicked into, or typed in): a 1.5px Navy · 100 border
 *            (7618:3588);
 *   Focus    reached with the keyboard and still empty: a 1px Gray · 60 border inside a 2px
 *            Navy · 100 ring, 3px out.
 * A text field matches :focus-visible however it is focused, so the field tells a click from a Tab
 * itself.
 */
export function SearchField({
  label,
  onClear,
  clearLabel = "Clear search",
  className,
  ...rest
}: SearchFieldProps) {
  // Filled follows `value` when the field is controlled, and what has been typed when it is not.
  const controlled = rest.value !== undefined;
  const [typed, setTyped] = useState(String(rest.defaultValue ?? "") !== "");
  const filled = controlled ? String(rest.value) !== "" : typed;
  const [focused, setFocused] = useState(false);
  // State, not a ref: a click on a field that already has keyboard focus must re-render it as active.
  const [pointer, setPointer] = useState(false);
  const state = !focused ? "idle" : pointer || filled ? "active" : "focus";
  return (
    <label
      data-filled={filled}
      data-state={state}
      onPointerDownCapture={() => setPointer(true)}
      onFocus={() => setFocused(true)}
      onBlur={() => {
        setPointer(false);
        setFocused(false);
      }}
      className={cx(
        "border-(--search-border) w-(--search-width) h-(--search-height) inline-flex max-w-full items-center gap-2 rounded-3xl border-[0.5px] bg-white pl-4 pr-2",
        "data-[state=focus]:border-(--search-focus-border) data-[state=focus]:shadow-[inset_0_0_0_0.5px_var(--search-focus-border)]",
        "data-[state=focus]:outline-(--search-focus-ring) data-[state=focus]:outline-2 data-[state=focus]:outline-offset-[3px]",
        "data-[state=active]:border-(--search-active-border) data-[state=active]:shadow-[inset_0_0_0_1px_var(--search-active-border)]",
        className,
      )}
    >
      <span className="text-(--search-icon) flex shrink-0 items-center">
        <SearchGlyph />
      </span>
      <input
        type="search"
        aria-label={label}
        className="text-(--search-text) placeholder:text-(--search-placeholder) min-w-0 flex-1 bg-transparent text-sm leading-6 outline-none [&::-webkit-search-cancel-button]:hidden"
        {...rest}
        onChange={(e) => {
          setTyped(e.target.value !== "");
          rest.onChange?.(e);
        }}
      />
      {filled && onClear && (
        <button
          type="button"
          aria-label={clearLabel}
          onClick={(e) => {
            const input = e.currentTarget.closest("label")?.querySelector("input");
            onClear();
            // An uncontrolled field is emptied by its owner; read it back once that has happened.
            if (!controlled) queueMicrotask(() => setTyped((input?.value ?? "") !== ""));
            input?.focus();
          }}
          className="text-(--search-icon) focus-visible:outline-(--link-focus-ring) flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-full focus-visible:outline-2"
        >
          <CloseGlyph size={12} />
        </button>
      )}
    </label>
  );
}

export interface SegmentOption<T extends string> {
  value: T;
  label: string;
  icon?: ComponentType<IconProps>;
}

export interface SegmentedControlProps<T extends string> {
  options: SegmentOption<T>[];
  value: T;
  onChange: (value: T) => void;
  /** The group's name, e.g. "View as". */
  label: string;
  /** "default" for white surfaces, "onDark" for the blue hero. */
  tone?: "default" | "onDark";
  className?: string;
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  label,
  tone = "default",
  className,
}: SegmentedControlProps<T>) {
  const dark = tone === "onDark";
  return (
    <div
      role="group"
      aria-label={label}
      className={cx(
        "flex flex-wrap",
        dark
          ? "gap-2"
          : "bg-(--segmented-track-bg) border-(--segmented-track-border) w-fit gap-[15px] rounded-full border-[0.5px] p-1",
        className,
      )}
    >
      {options.map(({ value: v, label: l, icon: Icon }) => {
        const on = v === value;
        return (
          <button
            key={v}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(v)}
            className={cx(
              "inline-flex cursor-pointer items-center gap-1 rounded-full px-3.5 py-1.5 text-sm leading-6",
              FOCUS,
              !dark && "focus-visible:outline-offset-(--focus-ring-offset)",
              dark && "focus-visible:outline-white",
              on &&
                !dark &&
                "bg-(--segmented-selected-bg) text-(--segmented-selected-fg) font-medium",
              on &&
                dark &&
                "bg-(--segmented-on-dark-selected-bg) text-(--segmented-on-dark-selected-fg) font-semibold",
              !on &&
                !dark &&
                "text-(--segmented-fg) hover:bg-(--segmented-hover-bg) bg-transparent transition-colors",
              !on && dark && "text-(--segmented-on-dark-fg) bg-transparent hover:underline",
            )}
          >
            {Icon && <Icon size={20} />}
            {l}
          </button>
        );
      })}
    </div>
  );
}

export interface FilterChipProps {
  children: ReactNode;
  /** Removes the filter. The chip's name says so: "Remove filter: …". */
  onRemove: () => void;
}

export function FilterChip({ children, onRemove }: FilterChipProps) {
  return (
    <button
      type="button"
      onClick={onRemove}
      className={cx(
        "rounded-(--tag-radius) border-(--tag-border) text-(--tag-fg) inline-flex cursor-pointer items-center gap-1 border-[0.5px] bg-white px-1.5 py-0.5 text-xs font-medium leading-5",
        FOCUS,
      )}
    >
      <span className="sr-only">Remove filter: </span>
      {children}
      <CloseGlyph size={12} />
    </button>
  );
}
