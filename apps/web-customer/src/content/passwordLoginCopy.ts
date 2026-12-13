import { MIN_PASSWORD_LENGTH } from "@mckesson/api-types";

// The dev/QA-only email + password page (/login/ba, ADR-0009). Not linked from anywhere: people type
// the address. The wording is deliberately plain.
export const PASSWORD_LOGIN = {
  title: "Sign in with email and password",
  intro: "For development and QA environments only.",
  emailLabel: "Email address",
  passwordLabel: "Password",
  show: "Show",
  hide: "Hide",
  continue: "Continue",
  checking: "Checking…",
  noAccount: "No account was found for this email address.",
  submit: "Sign in",
  submitting: "Signing in…",
  wrong: "The email or password is incorrect.",
  unavailable: "Password sign-in is not available in this environment.",
  failed: "Something went wrong. Try again.",
  reference: (ref: string) => `Reference: ${ref}`,
  // First-time password
  setupTitle: "Choose your password",
  setupIntro: "Confirm who you are with the details you gave us, then choose a password.",
  dobLabel: "Date of birth",
  answerLabel: "Your answer",
  newPasswordLabel: "New password",
  confirmPasswordLabel: "Repeat the new password",
  setupSubmit: "Set password and sign in",
  setupSubmitting: "Setting password…",
  setupWrong: "The details do not match.",
  passwordSetSignIn: "Your password is set. Sign in with it.",
  passwordRules: `The password must have at least ${MIN_PASSWORD_LENGTH} characters.`,
  passwordsDiffer: "The two passwords are not the same.",
  dobMissing: "Enter your complete date of birth (day, month and year).",
  answersMissing: "Answer both questions.",
  back: "Use a different email",
} as const;
