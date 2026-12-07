export const API_PATHS = {
  health: "/health",
  customer: "/customer/:id",
  customers: "/customers",
  me: "/me",
  validation: "/validation/:customerId",
  intakeClassify: "/intake/classify",
  requirementsConfig: "/requirements/config",
  documentsUpload: "/documents/upload",
  documentsStatus: "/documents/:uploadId",
  brokersDea: "/brokers/dea/:license",
  brokersAccreditation: "/brokers/accreditation/:npi",
  brokersCredit: "/brokers/credit/:taxId",
  onboardingSave: "/onboarding/save",
  onboardingSubmit: "/onboarding/submit",
  onboardingStatus: "/onboarding/:id/status",
  onboardingAction: "/onboarding/:id/action",
  insights: "/insights/:customerId",
  whoami: "/auth/whoami",
  // Server-side (BFF) login for internal staff: the backend runs the Okta code
  // exchange and keeps the tokens; the browser holds only a session cookie.
  authLogin: "/auth/login",
  authCallback: "/auth/callback",
  authLogout: "/auth/logout",
  authMe: "/auth/me",
  // Session timeout (1.9a/1.9b): reading the status is not activity; extend is.
  authSession: "/auth/session",
  authSessionExtend: "/auth/session/extend",
  // Staff app: which access screen applies (1.6 / 1.7 / Command Center).
  staffAccess: "/api/access",
  staffAdminSettings: "/api/admin/settings",
  // Command Center: the caller's work queue for one of their roles, the dashboard actions,
  // and notifications.
  staffQueue: "/api/queue",
  staffCaseAssign: "/api/cases/:caseId/assign",
  staffCaseRelease: "/api/cases/:caseId/release",
  staffCasePickup: "/api/cases/:caseId/pickup",
  staffNotifications: "/api/notifications",
  staffNotificationsRead: "/api/notifications/read",
  // Customer sign-in screens (email -> password or passkey -> emailed code). The BFF
  // drives the identity provider and enforces the order.
  signinState: "/auth/signin/state",
  signinIdentify: "/auth/signin/identify",
  signinPassword: "/auth/signin/password",
  signinCode: "/auth/signin/code",
  signinResend: "/auth/signin/code/resend",
  signinCancel: "/auth/signin/cancel",
  signinMethod: "/auth/signin/method",
  signinPasskeyOptions: "/auth/signin/passkey/options",
  signinPasskey: "/auth/signin/passkey",
  // 3.11 "Can't use your passkey?": the password instead, then (3.12) a new passkey that
  // replaces the lost one, or "Not now".
  signinPasskeyLost: "/auth/signin/passkey/lost",
  signinPasskeyReplaceOptions: "/auth/signin/passkey/replace/options",
  signinPasskeyReplace: "/auth/signin/passkey/replace",
  signinPasskeyReplaceSkip: "/auth/signin/passkey/replace/skip",
  signinResendInvitation: "/auth/signin/resend-invitation",
  // okta_js transport: the browser drives Okta, the BFF starts and completes the attempt.
  signinOktaStart: "/auth/signin/okta/start",
  signinOktaComplete: "/auth/signin/okta/complete",
  // 3.11 under okta_js: marks the attempt so the BFF offers a new passkey after the code (3.12).
  signinOktaLostPasskey: "/auth/signin/okta/lost-passkey",
  signinOktaActivationStart: "/auth/signin/okta/activation/start",
  // Invitation and activation (2.x)
  activationStart: "/auth/activation/start",
  // The invitation's login screen: Continue goes on to Create password (step 1 of 3).
  activationContinue: "/auth/activation/continue",
  activationPassword: "/auth/activation/password",
  // Set up a passkey (step 2 of 3): fresh creation options, the new passkey, and skipping it
  // when this device cannot create one.
  activationPasskeyOptions: "/auth/activation/passkey/options",
  activationPasskey: "/auth/activation/passkey",
  activationPasskeySkip: "/auth/activation/passkey/skip",
  activationMfa: "/auth/activation/mfa",
  activationMfaResend: "/auth/activation/mfa/resend",
  activationRequestInvitation: "/auth/activation/request-invitation",
  activationResendInvitation: "/auth/activation/resend-invitation",
  // Password recovery (3.6 to 3.10)
  recoveryStart: "/auth/recovery/start",
  recoveryResend: "/auth/recovery/resend",
  recoveryToken: "/auth/recovery/token",
  recoveryPassword: "/auth/recovery/password",
  // okta_js transport: the browser runs Okta's recovery; the BFF opens and closes the attempt.
  recoveryOktaStart: "/auth/recovery/okta/start",
  recoveryOktaFinish: "/auth/recovery/okta/finish",
  // Shared sign-in page: which login (staff or customer) does this email use?
  authRoute: "/auth/route",
  // Legal documents (terms, privacy) shown in the portal; public, no sign-in.
  legalDocument: "/legal/:slug",
} as const;

export type ApiPath = (typeof API_PATHS)[keyof typeof API_PATHS];

export function buildPath(path: string, params: Record<string, string>): string {
  let result = path;
  for (const [key, value] of Object.entries(params)) {
    result = result.replace(`:${key}`, encodeURIComponent(value));
  }
  return result;
}
