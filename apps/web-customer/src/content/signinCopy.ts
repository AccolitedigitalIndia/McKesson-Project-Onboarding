// Sign-in screen copy, taken from the wireframes ("Login Userflow", Figma node
// 404:12). The branded design (418:1712) is the visual reference only.
//
// Deliberate edits to the wireframe text, pending confirmation:
//   * "network ID" removed everywhere: sign-in is email only.
//   * 0.2 field label "Network ID or email address" -> "Email address".
// Keep all sign-in strings here so copy changes do not touch the screens.

export const BRAND = {
  product: "McKesson OnBoard",
  copyright: "©2026 McKesson Corporation",
} as const;

// Left-panel copy. 0.1/0.2 use the welcome message; the customer screens use
// the onboarding message.
export const EMAIL_SCREEN = {
  // 0.1 (latest design: Figma "CR - UI Sign In - Create Account", 1:2059)
  title: "Log In",
  emailLabel: "Email address",
  emailPlaceholder: "jane.doe@customerco.com",
  forgotEmail: "Forgot email",
  submit: "Continue",
  submitting: "Checking…",
  // "Still need help?" block under the divider.
  helpTitle: "Still need help?",
  helpCustomers: "New customers can contact their McKesson representative.",
  helpStaffPrefix: "McKesson employees should ",
  itSupport: "contact IT Support",
  invalidEmail: "Enter a valid email address.",
} as const;

export const NOT_FOUND_SCREEN = {
  // 0.2 (Figma 1:1689)
  title: "We couldn't find your account",
  intro:
    "We were unable to match that email to a McKesson account. Check what you entered, or use the email address from your invitation.",
  error: "We couldn't log you in with that email address.",
  submit: "Try again",
} as const;

export const PASSWORD_SCREEN = {
  // 3.1 / 3.2
  title: "Welcome back",
  signingInAs: (masked: string) => `Signing in as ${masked}`,
  passwordLabel: "Password",
  // Names of the eye toggle in the field (read by screen readers).
  show: "Show password",
  hide: "Hide password",
  forgotPassword: "Forgot password",
  submit: "Log In",
  submitting: "Logging in…",
  wrongPassword: "That password isn't right. Try again or reset your password.",
  notYou: "Not you?",
  differentEmail: "Use a different email",
} as const;

export const CODE_SCREEN = {
  // 3.4
  title: "Verify it's you",
  sentTo: (masked: string) =>
    `We sent you a 6-digit code to ${masked}. Enter it below to continue.`,
  codeLabel: "6-digit verification code",
  digitLabel: (n: number) => `Digit ${n} of 6`,
  // Error banner (Figma 1:982): title, then the attempt count.
  wrongCodeTitle: "That code isn't right",
  wrongCode: (attempt: number, max: number) =>
    `Check the most recent email and try again. Attempt ${attempt} of ${max}.`,
  // Not in the wireframes (added): the provider reports the code has expired.
  expired: "That code has expired. Select Resend to get a new one.",
  resendPrefix: "Didn't get a code?",
  resend: "Resend",
  resent: "We've sent a new code.",
  resendTooSoon: (seconds: number) => `You can request a new code in ${seconds} seconds.`,
  submit: "Verify",
  submitting: "Verifying…",
  incomplete: "Enter all 6 digits.",
} as const;

export const LOCKED_SCREEN = {
  // 3.5
  title: "Your account is temporarily locked",
  body: "There were too many unsuccessful sign-in attempts. For your security, we've paused sign-in for this account.",
  resetPassword: "Reset your password",
  contactSupport: "Contact support",
  // Only shown when the lockout policy auto-unlocks (VITE_LOCKOUT_AUTO_UNLOCK_MINUTES).
  autoUnlock: (minutes: number) =>
    `The lock lifts by itself after ${minutes} ${minutes === 1 ? "minute" : "minutes"}. You can also reset your password to sign in now.`,
} as const;

export const STAFF_REDIRECT_SCREEN = {
  // 1.1 (McKesson's own sign-in does use network IDs, so the wireframe copy stays)
  // Figma 1:1650
  title: "Redirecting you to McKesson login",
  body: "We recognized your McKesson address. You'll log in using your network credentials.",
  waiting: "Redirecting to McKesson SSO…",
} as const;

export const STAFF_FAILURE_SCREEN = {
  // 1.10
  title: "We couldn't sign you in",
  body: "Something went wrong while verifying your account. This isn't your fault — please try again.",
  retry: "Try again",
  contactItSupport: "Contact IT Support",
} as const;

export const SIGNED_OUT_SCREEN = {
  // 1.9b
  title: "You've been signed out",
  // Figma 1:1874
  body: "Your session expired due to inactivity. Log in again to continue where you left off.",
  signInAgain: "Log in again",
} as const;

export const FAILURE_SCREEN = {
  // 3.14
  title: "We couldn't sign you in",
  body: "Something went wrong while signing you in. This isn't your fault. Please try again.",
  retry: "Try again",
  contactSupport: "Contact support",
  reference: (ref: string) => `Reference: ${ref}`,
} as const;

// Read by screen readers after every link that opens in a new tab.
export const NEW_TAB = "(opens in a new tab)";

// Shown under a support button whose link McKesson has not supplied yet.
export const LINK_UNAVAILABLE = "This link isn't available yet.";

// Not in the wireframes (added): shown when the API rate limit is hit.
export const RATE_LIMITED = "Too many attempts. Wait a minute, then try again.";

export const LEGAL = {
  // Legal line inside the card (Figma 1:2090)
  agreePrefix: "By logging in, you understand and agree to the ",
  agreeMiddle: " and ",
  agreeSuffix: ".",
  contactUs: "Contact Us",
  privacyNotice: "Privacy Notice",
  termsOfUse: "Terms of Use",
  doNotSell: "Do Not Sell My Information",
  // Legal page template (Figma 2535:4230)
  lastUpdated: "Last updated:",
  backToSignIn: "Back to sign in",
  // Not in Figma (added): the same link for someone already signed in.
  backToHome: "Back to OnBoard",
} as const;

// The portal's legal pages (/legal/<slug>). The text itself comes from the
// BFF (GET /legal/:slug); these are the titles shown while it loads or if it
// can't be loaded, and the messages around it. Not in Figma (added).
export const LEGAL_PAGE = {
  titles: {
    "terms-of-use": LEGAL.termsOfUse,
    "privacy-notice": LEGAL.privacyNotice,
    "do-not-sell": LEGAL.doNotSell,
  },
  loading: "Loading…",
  unavailable: "This page isn't available right now. Please try again later.",
  notFoundTitle: "Page not found",
  notFound: "We couldn't find that page.",
  retry: "Try again",
  reference: (ref: string) => `Reference: ${ref}`,
} as const;

// --- After sign-in (wireframes 0.5, 3.13, 1.9a) ---

export const APP_SHELL = {
  // The signed-in header's notifications button (Figma 2535:4111).
  notifications: "Notifications",
  // The account menu under the avatar (not in Figma).
  signOut: "Sign out",
  contactUs: "Contact Us",
} as const;

export const ROUTING_SCREEN = {
  // 0.5
  // Figma 1:2102 (same pattern as the staff app's 1.4)
  title: "Setting up your workspace…",
  body: "Reading your access, role and functional area.",
} as const;

export const HOME_SCREEN = {
  // 3.13
  title: (firstName: string) => (firstName ? `Welcome back, ${firstName}` : "Welcome back"),
  body: (customerName: string) =>
    `You're signed in to McKesson OnBoard. Your ${customerName} onboarding picks up right where you left off.`,
  continue: "Continue onboarding",
} as const;

// Full-page errors (StatusPage, Figma 2533:3995). Not in Figma (added).
export const ERROR_PAGE = {
  title: "Something went wrong",
  retry: "Try again",
} as const;

export const NOT_FOUND_PAGE = {
  title: "Page not found",
  body: "The page you're looking for doesn't exist or has moved.",
  home: "Go to the home page",
} as const;

export const NO_ACCESS_SCREEN = {
  // Signed in, but the account is not linked to a customer yet.
  title: "No customer account linked",
  body: (email: string | undefined) =>
    `${email ? `${email} is` : "Your account is"} not linked to a customer yet. Please contact your McKesson representative to be added.`,
  checkAgain: "Check again",
  signOut: "Sign out",
} as const;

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

// --- Phase 3: forgot email, passkeys, not activated --------------------------

export const FORGOT_EMAIL_SCREEN = {
  // Replaces wireframes 0.3/0.4 (decision: no lookup, just point to the representative).
  // 0.3 (Figma 1:1746)
  title: "Forgot your email address?",
  body: "Please contact your McKesson representative to confirm the email address associated with your account.",
  back: "Back to login",
} as const;

export const PASSKEY_SCREEN = {
  // 3.3: choose the first factor (accounts with a passkey). Changed from the wireframes: a
  // passkey no longer replaces the emailed code, so both choices lead to it.
  title: "Welcome back",
  signingInAs: (masked: string) => `Signing in as ${masked}. Choose how you want to log in.`,
  usePasskey: "Log in with a passkey",
  hint: "Your browser will ask for your face, fingerprint, or device PIN.",
  usePassword: "Log in with your password",
  nextCode: "Next, we'll email you a 6-digit code to confirm it's you.",
  waiting: "Waiting for your device…",
  failed: "We couldn't verify that passkey. Try again or log in with your password.",
  cancelled: "The passkey request was cancelled or timed out. Try again when you're ready.",
  unsupported: "This browser can't use passkeys. Log in with your password instead.",
  notYou: "Not you?",
  differentEmail: "Use a different email",
  // 3.11: lost or unavailable passkey. Leads to the password, then a new passkey (3.12).
  cantUsePasskey: "Can't use your passkey?",
} as const;

export const PASSWORD_EXTRA = {
  // 3.1 secondary action (shown only for accounts with a passkey)
  usePasskey: "Use a passkey",
  // 3.11: on the password after "Can't use your passkey?"
  lostPasskeyNote: "After the emailed code, you can set up a new passkey on this device.",
} as const;

export const REPLACE_PASSKEY_SCREEN = {
  // 3.12: after the password and the code, when the passkey was lost or unavailable (3.11).
  // No wireframe copy yet: wording to be reviewed.
  title: "Set up a new passkey",
  body: "You're verified. Set up a passkey on this device to log in faster next time. It replaces the passkey you couldn't use, so that one will stop working.",
  setUp: "Set up a passkey",
  waiting: "Waiting for your device…",
  cancel: "Cancel",
  tryAgain: "Try again",
  notNow: "Not now",
  notNowHint:
    'Your current passkey stays on your account. To set up a new one later, choose "Can\'t use your passkey?" when you log in.',
  cancelled: "The passkey request was cancelled or timed out. Try again, or choose Not now.",
  failed: "We couldn't set up a passkey on this device. Try again, or choose Not now.",
  unsupported:
    "This device or browser can't create a passkey. You can set one up next time on a device that can.",
  continue: "Continue",
} as const;

export const NOT_ACTIVATED_SCREEN = {
  // 3.16
  title: "Your account isn't activated yet",
  body: "Use the link in your invitation email to finish setting up your account. Password reset is available once your account is active.",
  resend: "Resend my invitation",
  helpPrefix: "Need help?",
  contactSupport: "Contact support",
} as const;

// Not in the wireframes (added): after any "send a new invitation" action.
export const INVITATION_SENT =
  "If we found an invitation for that email, we've sent a new one. Check your inbox.";

// --- Invitation and activation (2.x) -------------------------------------------

// Activation is three steps after the invitation's Log In screen: create a password, set up a
// passkey, then the emailed code. Changed from the wireframes, which had a method choice (2.6).
export const ACTIVATION_STEPS = {
  label: (step: number) => `Step ${step} of 3`,
} as const;

export const CREATE_PASSKEY_SCREEN = {
  // 2.7, step 2 of 3 (and 2.10, the passkey can't be created here)
  title: "Set up a passkey",
  body: "Next time, log in with your face, fingerprint, or device PIN instead of typing your password. Your browser will ask you to confirm.",
  waiting: "Waiting for your device…",
  cancel: "Cancel",
  tryAgain: "Try again",
  cancelled: "The passkey request was cancelled or timed out. Try again when you're ready.",
  // Browsers report "this device has no passkey option" the same way as a cancel, so the skip
  // is offered after a cancel too, worded for that case.
  cancelledSkipHint:
    "If this device can't create a passkey, you can continue with just your password.",
  failed:
    "We couldn't create a passkey on this device. Try again, or continue with just your password.",
  unsupported:
    "This device or browser can't create a passkey. You can continue with just your password.",
  skip: "Continue without a passkey",
} as const;

export const PASSWORD_RULE_LABELS = {
  min_length: "At least 10 characters",
  uppercase: "One uppercase letter",
  number: "One number",
  special: "One special character",
} as const;

export const CREATE_PASSWORD_SCREEN = {
  // 2.8, step 1 of 3
  title: "Create your password",
  body: (customer: string) =>
    `Choose a password for your ${customer || "McKesson OnBoard"} account. Next, you'll set up a passkey.`,
  // Figma 1:1066
  passwordLabel: "Create Password",
  confirmLabel: "Confirm Password",
  rulesTitle: "Password must include",
  submit: "Continue",
  // Not in the wireframes (added):
  mismatch: "The passwords don't match.",
  policy: "Your password doesn't meet all the requirements below.",
  rejected: "That password wasn't accepted. Choose a different one.",
  reused: "You've used this password too recently. Choose a different one.",
  met: "met",
  notMet: "not met",
} as const;

export const ENROLL_MFA_SCREEN = {
  // 2.9, step 3 of 3: the one emailed code. It proves the email and sets up the code sent at
  // every login.
  title: "Verify your email",
  sentTo: (masked: string) =>
    `We emailed a 6-digit code to ${masked}. Enter it below to finish setting up your account. We'll email you a new code each time you log in.`,
  submit: "Verify and finish",
} as const;

export const ACCOUNT_READY_SCREEN = {
  // 2.11
  title: "You're all set",
  body: "Your McKesson OnBoard account is ready. Next time, log in with what you just set up and a code we email you.",
  continue: "Continue to onboarding",
} as const;

export const EXPIRED_INVITATION_SCREEN = {
  // 2.5
  title: "This invitation link has expired",
  body: "Invitation links are valid for 72 hours. Request a new one below and we'll send it to the email on file.",
  emailLabel: "Work email address",
  submit: "Send me a new invitation",
} as const;

export const EXISTING_ACCOUNT_SCREEN = {
  // 2.2b
  title: "We found your McKesson account",
  body: (masked: string) =>
    `${masked} already has a McKesson sign-in. Use it to continue. There is nothing new to create.`,
  signIn: "Sign in with my McKesson account",
  notMine: "This isn't my account",
  helpPrefix: "Need help?",
  contactSpecialist: "Contact your McKesson onboarding specialist",
} as const;

export const VERIFICATION_LOCKED_SCREEN = {
  // 2.4
  title: "Verification locked",
  body: "You've reached the maximum number of attempts. For your security, this verification link has been disabled.",
  requestNew: "Request a new invitation",
  contactSupport: "Contact support",
} as const;

// --- Password recovery (3.6 to 3.10) ---------------------------------------------

export const FORGOT_PASSWORD_SCREEN = {
  // 3.6
  title: "Reset your password",
  body: "Enter your email and we'll send you a link to reset your password.",
  emailLabel: "Email address",
  submit: "Send reset link",
  back: "Back to sign in",
  // Shown when the address has no active account. That includes someone who was invited and has
  // not set up the account yet, so it sends them to the invitation first.
  notFound:
    "We couldn't find an active account for that email address. If you were invited, use the link in your invitation email to set up your account first. Otherwise, check the address you entered.",
} as const;

export const RESET_SENT_SCREEN = {
  // 3.7
  title: "Check your email",
  body: "If an account matches the email you entered, we've sent a password reset link.",
  resendPrefix: "Didn't get anything?",
  resend: "Resend",
  resent: "We've sent another link.",
  // Not in the wireframes (added):
  tooSoon: (seconds: number) => `You can request another link in ${seconds} seconds.`,
  back: "Back to sign in",
} as const;

// 3.7 under okta_js: Okta emails a code instead of a link (not in the wireframes).
export const RESET_CODE_SCREEN = {
  title: "Check your email",
  sentTo: (masked: string) =>
    masked
      ? `If an account matches, we sent a 6-digit code to ${masked}. Enter it to reset your password.`
      : "If an account matches, we sent a 6-digit code to your email. Enter it to reset your password.",
  submit: "Continue",
} as const;

export const SET_NEW_PASSWORD_SCREEN = {
  // 3.8
  title: "Set a new password",
  body: "Choose a new password for your account.",
  passwordLabel: "New password",
  confirmLabel: "Confirm new password",
  submit: "Reset password",
} as const;

export const RESET_EXPIRED_SCREEN = {
  // 3.9
  title: "This reset link has expired",
  body: "This link is no longer valid. Request a new reset link to continue.",
  emailLabel: "Email address",
  submit: "Send a new link",
} as const;

export const PASSWORD_UPDATED_SCREEN = {
  // 3.10
  title: "Your password has been updated",
  body: "Sign in with your new password to continue.",
  signIn: "Sign in",
} as const;
