import { z } from "zod";

// Customer sign-in: email -> password or passkey -> emailed code. Activation: invitation link ->
// Log In -> create password -> set up passkey -> emailed code. Mirrors the Signin*
// models in mckesson-onboard-shared-api (packages/python/mckesson-onboard-shared-api/src/shared_api/schemas.py).

export const SigninStepEnum = z.enum([
  "email",
  "password",
  "code",
  "not_found",
  "staff",
  "passkey",
  "not_activated",
  "locked",
  "failed",
  "done",
  "invitation_sent",
  "activation_signin",
  "create_passkey",
  "create_password",
  "enroll_mfa",
  "account_ready",
  "invitation_expired",
  "existing_account",
  "verification_locked",
  "reset_sent",
  "set_new_password",
  "reset_expired",
  "password_updated",
  // 3.12: after a lost-passkey sign-in, offer a new passkey that replaces the old ones.
  "replace_passkey",
]);
export type SigninStep = z.infer<typeof SigninStepEnum>;

export const SigninErrorEnum = z.enum([
  "invalid_password",
  "invalid_code",
  "code_expired",
  "resend_too_soon",
  "passkey_failed",
  "password_policy",
  "password_reused",
  "password_rejected",
]);
export type SigninError = z.infer<typeof SigninErrorEnum>;

export const SigninIdentifyRequestSchema = z.object({
  email: z.string().email().max(254),
});
export type SigninIdentifyRequest = z.infer<typeof SigninIdentifyRequestSchema>;

export const SigninPasswordRequestSchema = z.object({
  password: z.string().min(1).max(1024),
});
export type SigninPasswordRequest = z.infer<typeof SigninPasswordRequestSchema>;

export const SigninCodeRequestSchema = z.object({
  code: z.string().regex(/^\d{6}$/),
});
export type SigninCodeRequest = z.infer<typeof SigninCodeRequestSchema>;

export const SigninStepResponseSchema = z.object({
  step: SigninStepEnum,
  maskedEmail: z.string().nullish(),
  // The full email, only with activation_signin (the invitation's login screen).
  email: z.string().nullish(),
  error: SigninErrorEnum.nullish(),
  attempt: z.number().int().nullish(),
  maxAttempts: z.number().int().nullish(),
  retryAfterSeconds: z.number().int().nullish(),
  reference: z.string().nullish(),
  redirectTo: z.string().nullish(),
  hasPasskey: z.boolean().nullish(),
  passkeyOptions: z.record(z.unknown()).nullish(),
  // 3.11: the customer can't use their passkey; a new one is offered after the code.
  lostPasskey: z.boolean().nullish(),
  customerName: z.string().nullish(),
  failedRules: z.array(z.string()).nullish(),
  // With password_rejected: the identity provider's own text for a rejection we have no copy for.
  errorMessage: z.string().max(200).nullish(),
});
export type SigninStepResponse = z.infer<typeof SigninStepResponseSchema>;

// okta_js transport (SIGNIN_TRANSPORT=okta_js): the browser signs in with Okta
// (okta-auth-js); the BFF only starts and completes the attempt.
export const OktaStartRequestSchema = z.object({
  email: z.string().email().max(254),
});
export type OktaStartRequest = z.infer<typeof OktaStartRequestSchema>;

export const OktaStartResponseSchema = z.object({
  step: z.enum(["staff", "idx", "not_found"]),
  redirectTo: z.string().nullish(),
  state: z.string().nullish(),
});
export type OktaStartResponse = z.infer<typeof OktaStartResponseSchema>;

export const OktaCompleteRequestSchema = z.object({
  state: z.string().min(1).max(256),
  interactionCode: z.string().min(1).max(2048),
  codeVerifier: z.string().min(43).max(128),
});
export type OktaCompleteRequest = z.infer<typeof OktaCompleteRequestSchema>;

export const OktaRecoveryFinishRequestSchema = z.object({
  state: z.string().min(1).max(256),
});
export type OktaRecoveryFinishRequest = z.infer<typeof OktaRecoveryFinishRequestSchema>;

export const SigninPasskeyRequestSchema = z.object({
  credential: z.record(z.unknown()),
});
export type SigninPasskeyRequest = z.infer<typeof SigninPasskeyRequestSchema>;

export const ActivationStartRequestSchema = z.object({ token: z.string().min(8).max(512) });
export type ActivationStartRequest = z.infer<typeof ActivationStartRequestSchema>;

export const NewPasswordRequestSchema = z.object({ password: z.string().min(1).max(1024) });
export type NewPasswordRequest = z.infer<typeof NewPasswordRequestSchema>;

export const RecoveryStartRequestSchema = z.object({ email: z.string().email().max(254) });
export type RecoveryStartRequest = z.infer<typeof RecoveryStartRequestSchema>;

export const RecoveryTokenRequestSchema = z.object({ token: z.string().min(8).max(512) });
export type RecoveryTokenRequest = z.infer<typeof RecoveryTokenRequestSchema>;

// Password rules shown on 2.8 and 3.8. Mirrors
// apps/mckesson-onboard-bff-customer/src/app/signin/password_policy.py and the Okta policy.
export const PASSWORD_RULES = [
  { id: "min_length", test: (p: string) => p.length >= 10 },
  { id: "uppercase", test: (p: string) => /[A-Z]/.test(p) },
  { id: "number", test: (p: string) => /\d/.test(p) },
  { id: "special", test: (p: string) => /[^A-Za-z0-9]/.test(p) },
] as const;
export type PasswordRuleId = (typeof PASSWORD_RULES)[number]["id"];
