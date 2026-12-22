import { MIN_PASSWORD_LENGTH } from "@mckesson/api-types";

// Staff screen copy, from the wireframes ("Login Userflow", Figma 404:12).

// The signed-in header's notifications button (Figma 2535:4111).
export const NOTIFICATIONS = "Notifications";
// The account menu under the avatar (not in Figma).
export const SIGN_OUT = "Sign out";
// The account menu entry that opens the Workflow Test Console (dev and QA builds only).
export const TEST_CONSOLE = "Test console";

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
  title: "Your role no longer gives you access",
  body: "You're signed in, but your account has no role that gives you access to McKesson OnBoard right now. Request a role to see your Command Center.",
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

// The dev/QA-only email + password page (/login/ba, ADR-0009). Not linked from anywhere: people type
// the address. The wording is deliberately plain.
export const PASSWORD_LOGIN = {
  title: "Sign in with email and password",
  intro: "For development and QA environments only.",
  emailLabel: "Email address",
  passwordLabel: "Password",
  show: "Show",
  hide: "Hide",
  submit: "Sign in",
  submitting: "Signing in…",
  wrong: "The email or password is incorrect.",
  unavailable: "Password sign-in is not available in this environment.",
  failed: "Something went wrong. Try again.",
  reference: (ref: string) => `Reference: ${ref}`,
  continue: "Continue",
  checking: "Checking…",
  noAccount: "No account was found for this email address.",
  // First-time password
  setupTitle: "Choose your password",
  setupIntro: "Confirm who you are with the details you gave us, then choose a password.",
  answerLabel: "Your answer",
  newPasswordLabel: "New password",
  confirmPasswordLabel: "Repeat the new password",
  setupSubmit: "Set password and sign in",
  setupSubmitting: "Setting password…",
  setupWrong: "The details do not match.",
  passwordSetSignIn: "Your password is set. Sign in with it.",
  passwordRules: `The password must have at least ${MIN_PASSWORD_LENGTH} characters.`,
  passwordsDiffer: "The two passwords are not the same.",
  answersMissing: "Answer both questions.",
  back: "Use a different email",
} as const;

// Admin page: the grid of staff and the roles they hold.
export const ROLE_GRID = {
  title: "Staff and their roles",
  intro: "Everyone with a staff account and the roles they hold.",
  caption: "Staff and their roles",
  colName: "Name",
  colEmail: "Email",
  colStatus: "Status",
  colRoles: "Roles",
  noRoles: "No roles",
  unknownRole: "Inactive role",
  empty: "There are no staff yet.",
  searchLabel: "Find a person",
  searchHint: "Type part of a name or an email address.",
  noMatch: "Nobody matches.",
  colManage: "Manage",
  manage: "Manage roles",
  manageLabel: (name: string) => `Manage roles of ${name}`,
  loading: "Loading…",
  loadFailed: "We couldn't load the staff. Try again.",
  retry: "Try again",
  rowsLabel: "Rows per page",
  range: (from: number, to: number, total: number) => `${from}–${to} of ${total}`,
  previous: "Previous",
  next: "Next",
  pageLabel: (page: number, pages: number) => `Page ${page} of ${pages}`,
  status: { active: "Active", invited: "Invited", disabled: "Disabled" } as Record<string, string>,
} as const;

// Admin page: give staff their roles and take them away.
export const ROLE_ADMIN = {
  loading: "Loading…",
  loadFailed: "We couldn't load this. Try again.",
  retry: "Try again",
  rolesTitle: (name: string) => `Roles of ${name}`,
  close: "Close",
  noRoles: "This person has no roles.",
  remove: "Remove",
  removeLabel: (role: string, name: string) => `Remove the role ${role} from ${name}`,
  inactive: "inactive",
  confirmRemove: (role: string) => `Remove the role ${role}?`,
  confirmYes: "Yes, remove",
  confirmNo: "Cancel",
  confirmYesLabel: (role: string, name: string) => `Yes, remove the role ${role} from ${name}`,
  confirmNoLabel: (role: string, name: string) => `Cancel removing the role ${role} from ${name}`,
  addLabel: "Add a role",
  addPlaceholder: "Choose a role",
  add: "Add role",
  adding: "Adding…",
  nothingToAdd: "This person already has every role that can be given.",
  chooseRole: "Choose a role first.",
  added: (role: string) => `Added the role ${role}.`,
  removed: (role: string) => `Removed the role ${role}.`,
  // One sentence per error the service gives; anything else is the generic one.
  errors: {
    already_assigned: "This person already has that role.",
    not_a_member: "This person does not belong to the tenant the role is given in.",
    not_staff: "Only staff can hold roles.",
    role_not_found: "That role no longer exists. Reload the page.",
    role_not_for_staff: "That role is for customer contacts and cannot be given to staff.",
    role_has_no_permissions:
      "That role has no permissions yet, so it cannot be given to staff. Add a permission to it first.",
  } as Record<string, string>,
  forbidden: "You are not allowed to manage roles.",
  unavailable: "The role service is not reachable just now. Try again in a moment.",
  failed: "That did not work. Reload the page to see the current roles.",
} as const;

// Admin page: import people from a CSV (dev and QA only, ADR-0009).
export const USER_IMPORT = {
  title: "Import users",
  intro:
    "Add people from a CSV file. Each person is created ready to choose a password: on /login/ba they enter their email, then the answers you give here.",
  templateLink: "Download the CSV template",
  templateHelp:
    "Replace the two example rows, and fill in every answer: the template leaves answer_1 and answer_2 empty on purpose, and a file with any required value missing is refused. Required for everyone: email, display_name, user_type, tenant_code, date_of_birth, question_1, answer_1, question_2, answer_2. Staff (internal) also need a role and an existing internal tenant; customer contacts (external) need a customer tenant code and no role. Dates are YYYY-MM-DD or DD/MM/YYYY. Someone who already exists is left as they are.",
  fileLabel: "CSV file",
  submit: "Import",
  submitting: "Importing…",
  chooseFile: "Choose a CSV file first.",
  tooLarge: "The file is larger than 256 KB.",
  readFailed: "The file could not be read.",
  done: (created: number, exists: number) =>
    `${created} created, ${exists} already existed (left as they are).`,
  rejectedTitle: "Nothing was imported. Fix these and upload the file again:",
  problem: (line: number, column: string, message: string) =>
    `${line > 0 ? `Line ${line}` : "File"}${column ? `, ${column}` : ""}: ${message}`,
  unavailable: "User import is not available in this environment.",
  forbidden: "Only an administrator can import users.",
  notCsv: "The server did not accept the file as a CSV.",
  failed: "Something went wrong. Try again.",
} as const;
