import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { authProvider } from "../../lib/auth";

interface UserMenuProps {
  // Avatar size differs between the customer nav (36px) and internal nav (48px).
  size?: "sm" | "md";
}

const SIZE_CLASSES = {
  sm: "h-9 w-9 text-sm",
  md: "h-12 w-12 text-base",
} as const;

// Avatar button that opens a small menu with the signed-in user's identity
// and a Sign out action.
export function UserMenu({ size = "sm" }: UserMenuProps) {
  const { user, initials, displayName } = useCurrentUser();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const navigate = useNavigate();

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

  function handleSignOut() {
    setOpen(false);
    // signOut() ends the server session and then sends the browser to /login;
    // navigating now keeps the UI from lingering on a signed-in page meanwhile.
    authProvider.signOut();
    void navigate({ to: "/login" });
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-label={`User menu: ${displayName}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={`rounded-badge bg-primary text-cta-text flex cursor-pointer select-none items-center justify-center font-semibold ${SIZE_CLASSES[size]}`}
      >
        {initials}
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
            onClick={handleSignOut}
            className="text-text-primary hover:bg-page-bg block w-full cursor-pointer px-4 py-2 text-left text-sm transition-colors duration-150"
          >
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
