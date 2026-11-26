// Staff screen copy, from the wireframes ("Login Userflow", Figma 404:12).

// The signed-in header's notifications button (Figma 2535:4111).
export const NOTIFICATIONS = "Notifications";
// The account menu under the avatar (not in Figma).
export const SIGN_OUT = "Sign out";

export const ROLE_RESOLUTION = {
  // 1.4
  title: "Setting up your workspace…",
  body: "Reading your access, role and functional area.",
} as const;

export const NO_APP_ACCESS = {
  // 1.6, Figma 2533:3995
  title: "You don't have permission to access McKesson OnBoard",
  body: "You're signed in, but your account isn't part of the McKesson OnBoard access group. Contact IT Support to request access.",
  contactItSupport: "Contact IT Support",
  signOut: "Sign out",
} as const;

export const ROLE_PENDING = {
  // 1.7
  title: "Your role is being set up",
  body: "You can open McKesson OnBoard, but no role has been assigned to your account yet. Request a role to see your Command Center.",
  requestRole: "Request a role",
  contactItSupport: "Contact IT Support",
  signOut: "Sign out",
} as const;

export const ACCESS_DENIED = {
  // 1.8
  title: "You don't have access to this page",
  body: "This area is restricted based on your role and permissions.",
  back: "Return to my dashboard",
  mistakePrefix: "Think this is a mistake?",
  contactItSupport: "Contact IT Support",
} as const;

export const ADMIN_SETTINGS = {
  // Linked from the 1.5 header; the page itself is not designed yet.
  title: "Admin settings",
  body: "Admin settings are not built yet.",
  loading: "Loading…",
  loadFailed: "We couldn't load Admin settings.",
  retry: "Try again",
} as const;

// Not in the wireframes (added): an unexpected error on a staff screen.
export const APP_ERROR = {
  title: "Something went wrong",
  body: "We couldn't check your access just now. This isn't your fault. Please try again.",
  retry: "Try again",
} as const;

// Not in the wireframes (added): a staff URL that matches no page.
export const NOT_FOUND = {
  title: "Page not found",
  body: "The page you're looking for doesn't exist or has moved.",
  back: "Return to my dashboard",
} as const;

// Read by screen readers after every link that opens in a new tab.
export const NEW_TAB = "(opens in a new tab)";

// Shown under a support button whose link McKesson has not supplied yet.
export const LINK_UNAVAILABLE = "This link isn't available yet.";

export const SESSION_WARNING = {
  // 1.9a, Figma 2399:4878
  title: "Your session is about to expire",
  body: "For your security, you'll be signed out due to inactivity.",
  remaining: "Remaining",
  unsaved: "Any unsaved changes may be lost.",
  stay: "Stay logged in",
  signOut: "Sign out",
  // Not in Figma (added): "Stay logged in" could not reach the server.
  failed: "We couldn't keep you signed in. Check your connection and try again.",
} as const;
