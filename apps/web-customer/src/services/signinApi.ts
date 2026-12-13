/**
 * Customer sign-in API (email -> password -> email code).
 *
 * Same-origin /auth/signin/* calls: in dev the Vite proxy forwards /auth to
 * bff-customer, so the HttpOnly transaction and session cookies stay
 * first-party. The browser never sees a token. Responses are validated with
 * the shared Zod schema.
 */

import {
  API_PATHS,
  OktaCompleteRequestSchema,
  OktaRecoveryFinishRequestSchema,
  OktaStartResponseSchema,
  SigninStepResponseSchema,
  type OktaCompleteRequest,
  type OktaStartResponse,
  type SigninStepResponse,
} from "@mckesson/api-types";
import { ApiError } from "./onboardingApi";

// Any sign-in / activation / recovery step: POST with a body (or GET without).
export function signinFetch(path: string, body?: unknown): Promise<SigninStepResponse> {
  return bffRequest(path, body, SigninStepResponseSchema);
}

// The shared call: same-origin, cookies on, CSRF by Origin (the browser sets it). A failed status
// is an ApiError with no server text.
async function bffFetch(
  path: string,
  body: unknown,
  { keepalive = false }: { keepalive?: boolean } = {},
): Promise<Response> {
  // No body: a read (GET /state). With a body: a step (POST, CSRF-checked by Origin).
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    credentials: "include",
    // Lets the request finish even if the page closes right after sending it.
    ...(keepalive ? { keepalive: true } : {}),
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    // 422 (bad input), 429 (rate limited), 403 (origin), 5xx: no server text reaches the UI.
    throw new ApiError(response.status);
  }
  return response;
}

async function bffRequest<T>(
  path: string,
  body: unknown,
  schema: { parse: (data: unknown) => T },
  options: { keepalive?: boolean } = {},
): Promise<T> {
  const response = await bffFetch(path, body, options);
  return schema.parse(await response.json());
}

export function fetchSigninState(): Promise<SigninStepResponse> {
  return signinFetch(API_PATHS.signinState);
}

export function postIdentify(email: string): Promise<SigninStepResponse> {
  return signinFetch(API_PATHS.signinIdentify, { email });
}

export function postPassword(password: string): Promise<SigninStepResponse> {
  return signinFetch(API_PATHS.signinPassword, { password });
}

export function postCode(code: string): Promise<SigninStepResponse> {
  return signinFetch(API_PATHS.signinCode, { code });
}

export function postResendCode(): Promise<SigninStepResponse> {
  return signinFetch(API_PATHS.signinResend, {});
}

export async function postCancelSignin(): Promise<void> {
  const response = await fetch(API_PATHS.signinCancel, {
    method: "POST",
    credentials: "include",
  });
  if (!response.ok && response.status !== 204) throw new ApiError(response.status);
}

// --- okta_js transport: the BFF only starts and completes the attempt ---------

export const postOktaStart = (email: string): Promise<OktaStartResponse> =>
  bffRequest(API_PATHS.signinOktaStart, { email }, OktaStartResponseSchema);

// 3.11: the customer cannot use their passkey. Only marks the attempt on the BFF (204, no body);
// the password and the emailed code still run in Okta, and the BFF then offers 3.12.
export async function postOktaLostPasskey(): Promise<void> {
  await bffFetch(API_PATHS.signinOktaLostPasskey, {});
}

// Activation (invitation link): no email is known yet, so the body is empty;
// the activation token goes to auth-js only, never to the BFF.
export const postOktaActivationStart = (): Promise<OktaStartResponse> =>
  bffRequest(API_PATHS.signinOktaActivationStart, {}, OktaStartResponseSchema);

// Interaction code + PKCE verifier only; the BFF redeems them, never the browser.
export const postOktaComplete = (body: OktaCompleteRequest): Promise<SigninStepResponse> =>
  signinFetch(API_PATHS.signinOktaComplete, OktaCompleteRequestSchema.parse(body));

// Password recovery under okta_js: the BFF opens the attempt, and closes it after Okta has reset
// the password (it ends the user's sessions). Okta's own steps run in the browser.
export const postOktaRecoveryStart = (email: string): Promise<OktaStartResponse> =>
  bffRequest(API_PATHS.recoveryOktaStart, { email }, OktaStartResponseSchema);

// Keepalive: this call ends the user's old sessions and runs right after Okta accepts the new
// password, so it must survive a tab that closes at that moment. The `state` is the one /start
// returned for this attempt. The caller may retry: a transient failure (503) keeps the attempt.
export const postOktaRecoveryFinish = (state: string): Promise<SigninStepResponse> =>
  bffRequest(
    API_PATHS.recoveryOktaFinish,
    OktaRecoveryFinishRequestSchema.parse({ state }),
    SigninStepResponseSchema,
    { keepalive: true },
  );

// --- Phase 3 -----------------------------------------------------------------

export const postSwitchMethod = (method: "password" | "passkey") =>
  signinFetch(API_PATHS.signinMethod, { method });
export const postPasskeyOptions = () => signinFetch(API_PATHS.signinPasskeyOptions, {});
export const postPasskeySignin = (credential: Record<string, unknown>) =>
  signinFetch(API_PATHS.signinPasskey, { credential });
export const postResendInvitation = () => signinFetch(API_PATHS.signinResendInvitation, {});
// 3.11 "Can't use your passkey?", then 3.12: a new passkey that replaces the lost one, or "Not now".
export const postPasskeyLost = () => signinFetch(API_PATHS.signinPasskeyLost, {});
export const postPasskeyReplaceOptions = () =>
  signinFetch(API_PATHS.signinPasskeyReplaceOptions, {});
export const postPasskeyReplace = (credential: Record<string, unknown>) =>
  signinFetch(API_PATHS.signinPasskeyReplace, { credential });
export const postPasskeyReplaceSkip = () => signinFetch(API_PATHS.signinPasskeyReplaceSkip, {});

export const postActivationStart = (token: string) =>
  signinFetch(API_PATHS.activationStart, { token });
// The invitation's Log In screen: Continue goes on to the method choice (2.6).
export const postActivationContinue = () => signinFetch(API_PATHS.activationContinue, {});
export const postActivationPasskeyOptions = () =>
  signinFetch(API_PATHS.activationPasskeyOptions, {});
export const postActivationPasskey = (credential: Record<string, unknown>) =>
  signinFetch(API_PATHS.activationPasskey, { credential });
export const postActivationSkipPasskey = () => signinFetch(API_PATHS.activationPasskeySkip, {});
export const postActivationPassword = (password: string) =>
  signinFetch(API_PATHS.activationPassword, { password });
export const postActivationMfa = (code: string) => signinFetch(API_PATHS.activationMfa, { code });
export const postActivationMfaResend = () => signinFetch(API_PATHS.activationMfaResend, {});
export const postRequestInvitation = (email: string) =>
  signinFetch(API_PATHS.activationRequestInvitation, { email });
export const postLockedResendInvitation = () =>
  signinFetch(API_PATHS.activationResendInvitation, {});

export const postRecoveryStart = (email: string) => signinFetch(API_PATHS.recoveryStart, { email });
export const postRecoveryResend = () => signinFetch(API_PATHS.recoveryResend, {});
export const postRecoveryToken = (token: string) => signinFetch(API_PATHS.recoveryToken, { token });
export const postRecoveryPassword = (password: string) =>
  signinFetch(API_PATHS.recoveryPassword, { password });
