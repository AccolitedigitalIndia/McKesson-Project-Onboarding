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
  debugControls: "/debug/controls",
  debugReseed: "/debug/reseed",
  mockToken: "/auth/mock-token",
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
  // Customer sign-in screens (email -> password -> emailed code). The BFF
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
  signinResendInvitation: "/auth/signin/resend-invitation",
  // okta_js transport: the browser drives Okta, the BFF starts and completes the attempt.
  signinOktaStart: "/auth/signin/okta/start",
  signinOktaComplete: "/auth/signin/okta/complete",
  signinOktaActivationStart: "/auth/signin/okta/activation/start",
  // Invitation and activation (2.x)
  activationStart: "/auth/activation/start",
  // The invitation's login screen: Continue sends the email code (2.2).
  activationContinue: "/auth/activation/continue",
  activationMethod: "/auth/activation/method",
  activationBack: "/auth/activation/back",
  activationPasskey: "/auth/activation/passkey",
  activationPassword: "/auth/activation/password",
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
