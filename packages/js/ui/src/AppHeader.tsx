// Author: Mehzabeen Malik
//
// The header of signed-in pages (Figma "UI - Sign In and Create Account",
// 2535:4111): the logo, then the notifications button and the account. With
// `accountMenu`, the account opens a small menu (e.g. "Sign out"); the menu
// is not in Figma and uses the design system's card style.

import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type Ref,
} from "react";
import { cx } from "./cx";
import { NotificationsIcon } from "./icons";

/** Who is signed in, as the header shows it. */
export interface AccountSummary {
  /** Initials for the avatar, e.g. "DT". */
  initials: string;
  /** e.g. "Dr. Patel". */
  name: string;
  /** The second line, e.g. the practice ("Patel Ophthalmology") or the email. */
  detail?: string;
}

/** The header's notifications button. */
export interface HeaderNotifications {
  /** The button's name for screen readers, e.g. "Notifications, 3 unread". */
  label: string;
  onClick?: () => void;
  /** Unread count: a dot on the bell when above 0 (say the number in `label`). */
  unread?: number;
  /** The panel the bell opens is showing (sets aria-expanded). */
  expanded?: boolean;
  /** The panel under the bell (NotificationsPanel), shown while `expanded`. */
  panel?: ReactNode;
  buttonRef?: Ref<HTMLButtonElement>;
}

/** One choice in the account menu, e.g. "Sign out". */
export interface AccountMenuItem {
  label: string;
  onSelect: () => void;
}

export interface AppHeaderProps {
  logo: { src: string; alt: string };
  account?: AccountSummary;
  notifications?: HeaderNotifications;
  /** Choices under the account; the account becomes a button that opens them. */
  accountMenu?: AccountMenuItem[];
  /** Screen-reader text before the account's name. */
  accountLabel?: string;
  /** "white" (sign-in pages, default) or "tinted": Blue · 10, the staff dashboards
   * (Figma UI – Dashboard Nav, 2326:59112). */
  tone?: "white" | "tinted";
  /** A 0.5px rule under the header: the white header over a page with a rail. */
  divider?: boolean;
}

const FOCUS_RING =
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-(--focus-ring-offset) focus-visible:outline-(--link-focus-ring)";

/**
 * 72px, white, the 160px logo 80px from the left on desktop, and on the right
 * the notifications button (a 44px Link Blue bell, Blue · 5 behind it on hover)
 * and the account (avatar, name and detail; only the avatar shows on small
 * screens, the words stay for screen readers), 12px apart.
 */
export function AppHeader({
  logo,
  account,
  notifications,
  accountMenu,
  accountLabel = "Signed in as",
  tone = "white",
  divider = false,
}: AppHeaderProps) {
  return (
    <header
      className={`${tone === "tinted" ? "bg-(--app-header-tinted-bg)" : "bg-(--app-header-bg)"} ${divider ? "border-(--app-header-divider) border-b-[0.5px]" : ""} relative z-10 flex h-[72px] shrink-0 items-center justify-between gap-4 px-6 lg:px-20`}
    >
      <img src={logo.src} alt={logo.alt} width={160} height={22} className="h-[22px] w-[160px]" />
      <div className="flex min-w-0 items-center gap-3">
        {notifications && (
          // From 1024px the panel hangs from the bell's right edge. Narrower than that it is placed
          // against the header, 16px from the viewport's right (it is at most 100vw - 32px wide):
          // the account's name and role show after the bell from 640px, and with a long role a
          // panel up to 448px wide hung from the bell would start off the left of the screen.
          <div className="lg:relative">
            <button
              ref={notifications.buttonRef}
              type="button"
              aria-label={notifications.label}
              aria-expanded={notifications.panel ? !!notifications.expanded : undefined}
              aria-haspopup={notifications.panel ? "dialog" : undefined}
              onClick={notifications.onClick}
              className={`bg-(--app-header-bell-bg) hover:bg-(--app-header-bell-hover-bg) text-(--app-header-bell-fg) relative flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full ${FOCUS_RING}`}
            >
              <NotificationsIcon />
              {/* DS Navigation "New" (7540:5689): a Navy · 80 dot with a white edge at the bell's
                  top right. The count is in the button's name. */}
              {!!notifications.unread && (
                <span
                  aria-hidden="true"
                  data-unread-dot
                  className="bg-(--notice-dot-bg) absolute left-[24.25px] top-[13.25px] size-[5.5px] rounded-full border-[0.75px] border-white"
                />
              )}
            </button>
            {notifications.expanded && notifications.panel && (
              <div className="absolute right-4 top-[calc(100%+var(--notice-panel-gap))] z-50 lg:right-0 lg:top-[calc(100%+var(--notice-panel-gap-from-bell))]">
                {notifications.panel}
              </div>
            )}
          </div>
        )}
        {account &&
          (accountMenu && accountMenu.length > 0 ? (
            <AccountMenu account={account} items={accountMenu} accountLabel={accountLabel} />
          ) : (
            <div className="flex min-w-0 items-center gap-3">
              <AccountContent account={account} accountLabel={accountLabel} />
            </div>
          ))}
      </div>
    </header>
  );
}

function AccountContent({
  account,
  accountLabel,
}: {
  account: AccountSummary;
  accountLabel: string;
}) {
  return (
    <>
      <span
        aria-hidden="true"
        className="bg-(--avatar-bg) text-(--avatar-fg) type-body-l flex size-11 shrink-0 items-center justify-center rounded-full font-semibold"
      >
        {account.initials}
      </span>
      <span className="flex min-w-0 flex-col text-left text-sm/[21px] max-sm:sr-only">
        <span className="sr-only">{accountLabel} </span>
        <span className="text-(--account-name-fg) truncate font-semibold">{account.name}</span>
        {account.detail && (
          <span className="text-(--account-detail-fg) truncate">{account.detail}</span>
        )}
      </span>
    </>
  );
}

// A menu button (WAI-ARIA APG "Menu Button"): opening it moves focus to the
// first item; arrows, Home and End move between items; Escape closes it and
// returns focus to the button; Tab closes it and moves on from the button; a
// click outside closes it.
function AccountMenu({
  account,
  items,
  accountLabel,
}: {
  account: AccountSummary;
  items: AccountMenuItem[];
  accountLabel: string;
}) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    if (!open) return;
    itemRefs.current[0]?.focus();
    function onPointerDown(event: PointerEvent) {
      if (!containerRef.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  function close(returnFocus: boolean) {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }

  function onMenuKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    const current = itemRefs.current.indexOf(document.activeElement as HTMLButtonElement);
    const last = items.length - 1;
    const move = (index: number) => {
      event.preventDefault();
      itemRefs.current[index]?.focus();
    };
    if (event.key === "ArrowDown") move(current >= last ? 0 : current + 1);
    else if (event.key === "ArrowUp") move(current <= 0 ? last : current - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(last);
    else if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    } else if (event.key === "Tab") {
      // Put focus back on the account first, then let the browser's own Tab
      // (or Shift+Tab) move on from there, instead of losing focus to the page
      // when the focused item unmounts.
      close(true);
    }
  }

  return (
    <div ref={containerRef} className="relative min-w-0">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className={`rounded-(--app-menu-trigger-radius) flex min-w-0 cursor-pointer items-center gap-3 ${FOCUS_RING}`}
      >
        <AccountContent account={account} accountLabel={accountLabel} />
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={account.name}
          onKeyDown={onMenuKeyDown}
          className="bg-(--app-menu-bg) rounded-(--app-menu-radius) shadow-(--app-menu-shadow) min-w-(--app-menu-min-width) absolute right-0 top-[calc(100%+8px)] py-2"
        >
          {items.map((item, index) => (
            <button
              key={item.label}
              ref={(el) => {
                itemRefs.current[index] = el;
              }}
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={() => {
                close(true);
                item.onSelect();
              }}
              className="type-body-m text-(--app-menu-item-fg) hover:bg-(--app-menu-item-hover-bg) focus-visible:bg-(--app-menu-item-hover-bg) block w-full cursor-pointer px-4 py-2 text-left outline-none"
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** The page of a signed-in app: the header at the top and the content filling the rest, on the
 * app's white (--cc-page-bg). `fill`: from `lg` the page is exactly the window's height, so what
 * is under the header (a `DetailLayout`) scrolls inside it and the header stays in view. */
export function AppPage({
  children,
  fill = false,
  className,
}: {
  children: ReactNode;
  fill?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cx(
        "bg-(--cc-page-bg) flex min-h-screen flex-col",
        fill && "lg:h-dvh lg:overflow-hidden",
        className,
      )}
    >
      {children}
    </div>
  );
}

/** A block of the page between its side gutters (24 to 80px, --cc-page-gutter). */
export function PageGutter({
  children,
  as: Element = "div",
  className,
  ref,
}: {
  children: ReactNode;
  as?: "div" | "main";
  className?: string;
  ref?: Ref<HTMLDivElement>;
}) {
  return (
    <Element ref={ref} className={cx("px-(--cc-page-gutter)", className)}>
      {children}
    </Element>
  );
}
