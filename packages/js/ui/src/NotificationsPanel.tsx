// Author: Mehzabeen Malik
//
// Notifications panel (Figma "UI – Dashboard", 2237:40668): a Blue · 10 card with 24px corners
// and a soft shadow under the header bell. An H4 title with a close button, a Filter/Tabs
// switch (All Notifications / Unread), then sections ("Unread", "Earlier") of white cards: an
// unread dot and the time, the message, and the card's action button. Values from the
// --notice-* tokens.

import { useId, type ReactNode, type Ref } from "react";
import { cx } from "./cx";
import { CloseGlyph } from "./glyphs";

export interface NotificationsSection {
  label: string;
  /** e.g. the "Mark all as read" link. */
  action?: ReactNode;
  children: ReactNode;
}

export interface NotificationsPanelProps {
  title: string;
  closeLabel: string;
  onClose: () => void;
  /** The All / Unread switch (a SegmentedControl). */
  filter?: ReactNode;
  sections: NotificationsSection[];
  /** Shown when there are no sections: "You're all caught up." */
  empty?: ReactNode;
  closeRef?: Ref<HTMLButtonElement>;
  className?: string;
}

export function NotificationsPanel({
  title,
  closeLabel,
  onClose,
  filter,
  sections,
  empty,
  closeRef,
  className,
}: NotificationsPanelProps) {
  const titleId = useId();
  return (
    <div
      role="dialog"
      aria-labelledby={titleId}
      className={cx(
        "bg-(--notice-panel-bg) rounded-(--notice-panel-radius) shadow-(--notice-panel-shadow) text-(--table-fg) flex w-[min(28rem,calc(100vw-2rem))] flex-col gap-6 p-6",
        className,
      )}
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id={titleId} className="m-0 text-2xl font-medium leading-8">
          {title}
        </h2>
        <button
          ref={closeRef}
          type="button"
          aria-label={closeLabel}
          onClick={onClose}
          className="text-(--icon-button-fg) hover:bg-(--icon-button-hover-tint-on-blue) focus-visible:outline-(--link-focus-ring) -my-0.5 -mr-1.5 inline-flex size-9 cursor-pointer items-center justify-center rounded-full transition-colors focus-visible:outline-2"
        >
          <CloseGlyph />
        </button>
      </div>
      {filter}
      <div className="flex max-h-[min(60vh,32rem)] flex-col gap-6 overflow-y-auto">
        {sections.length === 0
          ? empty
          : sections.map((section) => (
              <section key={section.label} className="flex flex-col gap-3">
                <div className="flex items-center justify-between gap-3 text-sm leading-6">
                  <h3 className="m-0 font-normal">{section.label}</h3>
                  {section.action}
                </div>
                <ul className="m-0 flex list-none flex-col gap-4 p-0">{section.children}</ul>
              </section>
            ))}
      </div>
    </div>
  );
}

export interface NotificationCardProps {
  unread: boolean;
  /** "1hr ago", "Nov 22, 2026". */
  time: string;
  children: ReactNode;
  /** The card's button, e.g. "View details" (a tertiary Button or ButtonLink). */
  action?: ReactNode;
  unreadLabel?: string;
}

export function NotificationCard({
  unread,
  time,
  children,
  action,
  unreadLabel = "Unread",
}: NotificationCardProps) {
  return (
    <li className="bg-(--notice-card-bg) rounded-(--notice-card-radius) flex flex-col items-start gap-4 p-4">
      <div className="flex w-full flex-col gap-0.5">
        <p className="m-0 flex items-center gap-1">
          <span aria-hidden="true" className="inline-flex size-6 items-center justify-center">
            <span
              className={cx(
                "size-2.5 rounded-full",
                unread ? "bg-(--notice-unread-dot)" : "bg-transparent",
              )}
            />
          </span>
          {unread && <span className="sr-only">{unreadLabel}, </span>}
          <span className="text-(--notice-time-fg) text-xs leading-4">{time}</span>
        </p>
        <p className="m-0 text-sm leading-6">{children}</p>
      </div>
      {action}
    </li>
  );
}
