import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { getInitials, type AuthUser } from "@onboard/auth";
import { authProvider } from "../auth";
import mckLogo from "../assets/mck-logo.svg";
import { BellIcon } from "./dashboard/icons";

// Ported from web-customer's InternalTopNav (Figma 376:5322). Reports/Resources
// have no routes yet, so they render as aria-disabled spans. Admin settings
// (wireframe 1.5 header) is admin-only; others land on 1.8 Access Denied.
const NAV_ITEMS: { label: string; to?: "/internal/dashboard" | "/internal/admin" }[] = [
  { label: "Dashboard", to: "/internal/dashboard" },
  { label: "Reports" },
  { label: "Resources" },
  { label: "Admin settings", to: "/internal/admin" },
];

// Visual design: Figma "Header" (135:47361) — white bar, McKesson logo left,
// notifications bell + account menu right.
export function InternalTopNav() {
  return (
    <header className="border-b border-white/10 bg-white">
      <div className="mx-auto flex h-[72px] max-w-[1400px] items-center justify-between px-6 lg:px-20">
        <img src={mckLogo} alt="McKesson" width={132} height={18} className="h-[18px] w-auto" />
          <nav aria-label="Primary navigation" className="mr-auto ml-10 hidden md:block">
            <ul className="flex items-center gap-6">
              {NAV_ITEMS.map((item) => (
                <li key={item.label}>
                  {item.to ? (
                    <Link
                      to={item.to}
                      activeProps={{ "aria-current": "page", className: "opacity-100" }}
                      className="text-slate text-base font-semibold leading-6 opacity-80 transition-opacity duration-150 hover:opacity-100"
                    >
                      {item.label}
                    </Link>
                  ) : (
                    <span
                      aria-disabled="true"
                      title="Coming soon"
                      className="text-slate cursor-not-allowed text-base font-semibold leading-6 opacity-50"
                    >
                      {item.label}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </nav>
        <div className="flex items-center gap-3">
          <button
            type="button"
            aria-label="Notifications"
            className="flex size-11 cursor-pointer items-center justify-center rounded-full bg-tint-bell text-[18px] text-primary transition-colors duration-150 hover:bg-primary/10"
          >
            <BellIcon className="size-[18px]" />
          </button>
          <UserMenu />
        </div>
      </div>
    </header>
  );
}

function UserMenu() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    void authProvider.getUser().then(setUser);
  }, []);

  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: MouseEvent) {
      if (!containerRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const displayName = user?.name ?? user?.email ?? "User";

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-label={`User menu: ${displayName}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex cursor-pointer items-center gap-3 rounded-full text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
      >
        <span className="flex size-11 select-none items-center justify-center rounded-full bg-slate text-base font-semibold text-primary-light">
          {getInitials(user)}
        </span>
        <span className="hidden flex-col sm:flex">
          <span className="text-sm font-semibold leading-[21px] text-slate">{displayName}</span>
          {user?.email && (
            <span className="text-sm leading-[21px] text-[#4e4e4e]/75">{user.email}</span>
          )}
        </span>
      </button>

      {open && (
        <div
          role="menu"
          aria-label="User menu"
          className="bg-surface border-border rounded-input absolute right-0 z-50 mt-2 w-64 border py-1 shadow-lg"
        >
          <div className="border-border border-b px-4 py-3">
            <p className="text-text-primary truncate text-sm font-semibold">{displayName}</p>
            {user?.name && user.email && (
              <p className="text-text-secondary truncate text-xs">{user.email}</p>
            )}
          </div>
          <button
            type="button"
            role="menuitem"
            // Ends the server session, then returns to the shared sign-in screen.
            onClick={() => authProvider.signOut()}
            className="text-text-primary hover:bg-page-bg block w-full cursor-pointer px-4 py-2 text-left text-sm transition-colors duration-150"
          >
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
