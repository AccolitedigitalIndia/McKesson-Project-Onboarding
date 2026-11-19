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
  // Shared sign-in page: which login (staff or customer) does this email use?
  authRoute: "/auth/route",
} as const;

export type ApiPath = (typeof API_PATHS)[keyof typeof API_PATHS];

export function buildPath(path: string, params: Record<string, string>): string {
  let result = path;
  for (const [key, value] of Object.entries(params)) {
    result = result.replace(`:${key}`, encodeURIComponent(value));
  }
  return result;
}
