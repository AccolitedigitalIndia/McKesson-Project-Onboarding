import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { getInitials, type AuthUser } from "@mckesson/auth";
import { authProvider } from "../auth";
import { ACCESS_QUERY_KEY, canUseWfConsole, loadAccess } from "../lib/access";

// Ported from web-customer's InternalTopNav (Figma 376:5322). Reports/Resources
// have no routes yet, so they render as aria-disabled spans. Admin settings
// (wireframe 1.5 header) is admin-only; others land on 1.8 Access Denied.
type NavItem = {
  label: string;
  to?: "/internal/dashboard" | "/internal/admin" | "/internal/admin/console";
};
const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", to: "/internal/dashboard" },
  { label: "Reports" },
  { label: "Resources" },
  { label: "Admin settings", to: "/internal/admin" },
];

// The Workflow Test Console (dev and QA): only for staff who may use it; the server re-checks.
const CONSOLE_ITEM: NavItem = { label: "Test console", to: "/internal/admin/console" };

export function InternalTopNav() {
  const access = useQuery({ queryKey: ACCESS_QUERY_KEY, queryFn: () => loadAccess() });
  const items =
    access.data && canUseWfConsole(access.data) ? [...NAV_ITEMS, CONSOLE_ITEM] : NAV_ITEMS;
  return (
    <header
      className="flex h-20 shrink-0 items-center justify-between border-b border-solid border-b-[rgba(182,226,250,0.24)] px-6 md:px-12 xl:px-[135px]"
      style={{
        backgroundImage:
          "linear-gradient(90deg, rgba(0,123,199,0.08) 0%, rgba(0,123,199,0.08) 100%), linear-gradient(90deg, #143359 0%, #143359 100%)",
      }}
    >
      <div className="flex items-center gap-6">
        <span className="text-sidebar-text text-base font-bold tracking-tight">McKesson</span>
        <nav aria-label="Primary navigation">
          <ul className="flex items-center gap-6">
            {items.map((item) => (
              <li key={item.label}>
                {item.to ? (
                  <Link
                    to={item.to}
                    activeProps={{ "aria-current": "page", className: "opacity-100" }}
                    className="text-sidebar-text text-base font-semibold leading-6 opacity-80 transition-opacity duration-150 hover:opacity-100"
                  >
                    {item.label}
                  </Link>
                ) : (
                  <span
                    aria-disabled="true"
                    title="Coming soon"
                    className="text-sidebar-text cursor-not-allowed text-base font-semibold leading-6 opacity-50"
                  >
                    {item.label}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </nav>
      </div>

      <UserMenu />
    </header>
  );
}

// Avatar button opening a menu with the signed-in identity and Sign out.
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
        className="rounded-badge bg-primary text-cta-text flex h-12 w-12 cursor-pointer select-none items-center justify-center text-base font-semibold"
      >
        {getInitials(user)}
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
