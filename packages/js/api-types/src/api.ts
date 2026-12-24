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
  // Dev and QA only (ADR-0009): email + password sign-in, opened by typing /login/ba. Absent elsewhere.
  authPasswordLogin: "/auth/password/login",
  // Same page: does the address have a password yet, and the first-time choice of one.
  authPasswordStatus: "/auth/password/status",
  authChoosePassword: "/auth/password/set-password",
  // Dev and QA only, administrators only: create people from a CSV (they then choose a password).
  adminPasswordUsersImport: "/api/admin/password-users/import",
  // Administrators only: roles, who holds them, and the staff list (a pass-through to the user-service).
  adminAccessRoles: "/api/admin/access/auth-groups",
  adminAccessAssignments: "/api/admin/access/user-groups",
  adminAccessPermissions: "/api/admin/access/auth-permissions",
  adminAccessStaff: "/api/admin/access/users",
  // Staff app: which access screen applies (1.6 / 1.7 / Command Center).
  staffAccess: "/api/access",
  staffAdminSettings: "/api/admin/settings",
  // Command Center: the caller's work queue for one of their roles, the dashboard actions,
  // and notifications.
  staffQueue: "/api/queue",
  // Choose the role whose dashboard the person works in (the server keeps it with the session).
  staffView: "/api/me/view",
  // Case Details: one case, for the role it is opened in.
  staffCase: "/api/cases/:caseId",
  staffCaseAssign: "/api/cases/:caseId/assign",
  staffCaseRelease: "/api/cases/:caseId/release",
  staffCaseTasks: "/api/cases/:caseId/tasks",
  staffCaseTaskAnswer: "/api/cases/:caseId/tasks/:taskId/answer",
  // Sales' review before the release: settle a difference, change a preset setting.
  staffCaseReleaseIssue: "/api/cases/:caseId/release-review/issues/:issueId",
  staffCaseReleaseConfig: "/api/cases/:caseId/release-review/config/:key",
  staffNotifications: "/api/notifications",
  staffNotificationsRead: "/api/notifications/read",
  // Handoff readiness of an onboarding (the milestones each function needs).
  staffHandoffReadiness: "/workflow/onboardings/:id/milestones",
  // Task assignment (a department team lead gives a task to a specialist), the case as the
  // caller's role sees it, and the case view templates an administrator edits.
  staffTaskAssign: "/workflow/tasks/:id/assign",
  staffCaseView: "/workflow/cases/:id/view",
  // Hold, resume, cancel a case or answer one of its tasks (one door).
  staffCaseActions: "/workflow/cases/:id/actions",
  staffCaseViews: "/workflow/case-views",
  staffCaseViewTemplate: "/workflow/case-views/:code",
  staffCaseViewDraft: "/workflow/case-views/:code/draft",
  staffCaseViewPublish: "/workflow/case-views/:code/publish",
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

// The Workflow Test Console (staff app, Admin section). Every call goes to bff-internal's
// `/wfr/**` proxy, which adds the token and the tenant scope: the browser sends neither.
// The proxy answers 404 where the console is switched off.
const WF_CONSOLE_BASE = "/wfr";
export const WF_CONSOLE_PATHS = {
  cases: `${WF_CONSOLE_BASE}/cases`,
  caseDetail: `${WF_CONSOLE_BASE}/cases/:id`,
  caseTrash: `${WF_CONSOLE_BASE}/cases/:id/trash`,
  caseRestore: `${WF_CONSOLE_BASE}/cases/:id/restore`,
  caseMoveTime: `${WF_CONSOLE_BASE}/cases/:id/move-time`,
  startOptions: `${WF_CONSOLE_BASE}/start-options`,
  salesforceId: `${WF_CONSOLE_BASE}/salesforce-id`,
  customerName: `${WF_CONSOLE_BASE}/customer-name`,
  tenantCode: `${WF_CONSOLE_BASE}/tenant-code`,
  inbox: `${WF_CONSOLE_BASE}/inbox`,
  outbox: `${WF_CONSOLE_BASE}/outbox`,
  tasks: `${WF_CONSOLE_BASE}/tasks`,
  taskApprove: `${WF_CONSOLE_BASE}/tasks/:id/approve`,
  events: `${WF_CONSOLE_BASE}/events`,
  documentsUpload: `${WF_CONSOLE_BASE}/documents/upload`,
  milestones: `${WF_CONSOLE_BASE}/onboardings/:id/milestones`,
  staff: `${WF_CONSOLE_BASE}/staff`,
  outboxRetry: `${WF_CONSOLE_BASE}/outbox/:id/retry`,
  // The Configurator Engine tab (the engine's /configurator routes need configurator.access).
  cfgWorkflows: `${WF_CONSOLE_BASE}/configurator/workflows`,
  cfgVersion: `${WF_CONSOLE_BASE}/configurator/versions/:id`,
  cfgDraft: `${WF_CONSOLE_BASE}/configurator/workflows/:key/draft`,
  cfgValidate: `${WF_CONSOLE_BASE}/configurator/versions/:id/validate`,
  cfgApprove: `${WF_CONSOLE_BASE}/configurator/versions/:id/approve`,
  cfgPublish: `${WF_CONSOLE_BASE}/configurator/versions/:id/publish`,
  cfgVersionMilestones: `${WF_CONSOLE_BASE}/configurator/versions/:id/milestones`,
  cfgStep: `${WF_CONSOLE_BASE}/configurator/steps/:id`,
  cfgDependency: `${WF_CONSOLE_BASE}/configurator/dependencies/:id`,
  cfgAction: `${WF_CONSOLE_BASE}/configurator/actions/:id`,
  cfgFact: `${WF_CONSOLE_BASE}/configurator/facts/:id`,
  cfgMilestone: `${WF_CONSOLE_BASE}/configurator/milestones/:id`,
} as const;
