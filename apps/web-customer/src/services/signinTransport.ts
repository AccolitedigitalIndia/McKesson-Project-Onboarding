/**
 * Sign-in transport switch. `gateway` talks to the BFF sign-in routes
 * (signinApi); `okta_js` runs okta-auth-js in the browser (oktaIdxTransport).
 * The choice is made per call, not at module load, so it can change in tests.
 */

import { WEB_ENV, type SigninStepResponse } from "@lasso/api-types";
import * as idx from "./signin/oktaIdxTransport";
import * as gateway from "./signinApi";

const useOktaJs = (): boolean => WEB_ENV.signinTransport === "okta_js";

export const fetchSigninState = async (): Promise<SigninStepResponse> =>
  useOktaJs() ? withLoginStep(await idx.idxState()) : gateway.fetchSigninState();

export const postIdentify = (email: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxIdentify(email) : gateway.postIdentify(email);

export const postPassword = (password: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxPassword(password) : gateway.postPassword(password);

export const postCode = (code: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxCode(code) : gateway.postCode(code);

export const postResendCode = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxResendCode() : gateway.postResendCode();

export const postCancelSignin = (): Promise<void> =>
  useOktaJs() ? idx.idxCancel() : gateway.postCancelSignin();

export const postPasskeyOptions = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxPasskeyOptions() : gateway.postPasskeyOptions();

export const postPasskeySignin = (
  credential: Record<string, unknown>,
): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxPasskeySignin(credential) : gateway.postPasskeySignin(credential);

export const postSwitchMethod = (method: "password" | "passkey"): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxSwitchMethod(method) : gateway.postSwitchMethod(method);

// Invitation link, Log In step and method choice (2.x).
//
// One emailed code (2.9), after the sign-in method: the link opens the Log In step for the
// invited email, Continue goes to the method choice. With okta_js the steps after the link come
// from Okta, which has no Log In step, so it is put in front here: until Continue, the state is
// the Log In step whenever Okta is on the method choice (or, for a policy that asks for the email
// first, on that code). Memory only: a reload goes straight to where Okta is.
let loginPending = false;
const BEHIND_LOGIN_STEP: readonly string[] = ["choose_method", "enroll_mfa"];

function withLoginStep(result: SigninStepResponse): SigninStepResponse {
  const email = idx.idxActivationEmail();
  if (!loginPending || !email || result.error || !BEHIND_LOGIN_STEP.includes(result.step)) {
    return result;
  }
  return { step: "activation_signin", email };
}

export const postActivationStart = async (token: string): Promise<SigninStepResponse> => {
  if (!useOktaJs()) return gateway.postActivationStart(token);
  loginPending = false;
  const result = await idx.idxActivationStart(token);
  const email = idx.idxActivationEmail();
  if (!email || result.error || !BEHIND_LOGIN_STEP.includes(result.step)) return result;
  loginPending = true;
  return { step: "activation_signin", email };
};

// Continue on the Log In step: on to where Okta is (the method choice). Reads only.
export const postActivationContinue = async (): Promise<SigninStepResponse> => {
  if (!useOktaJs()) return gateway.postActivationContinue();
  loginPending = false;
  return idx.idxState();
};

export const postActivationMethod = (
  method: "passkey" | "password",
): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationMethod(method) : gateway.postActivationMethod(method);

export const postActivationBack = (passkeyUnavailable = false): Promise<SigninStepResponse> =>
  useOktaJs()
    ? idx.idxActivationBack(passkeyUnavailable)
    : gateway.postActivationBack(passkeyUnavailable);

// Passkey path (2.7 register the new passkey).

export const postActivationPasskey = (
  credential: Record<string, unknown>,
): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationPasskey(credential) : gateway.postActivationPasskey(credential);

// Password path (2.8 create the password, 2.9 the emailed code as MFA).

export const postActivationPassword = (password: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationPassword(password) : gateway.postActivationPassword(password);

export const postActivationMfa = (code: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationMfa(code) : gateway.postActivationMfa(code);

export const postActivationMfaResend = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationMfaResend() : gateway.postActivationMfaResend();

// Password recovery (3.6 to 3.10). Under okta_js Okta emails a code and the browser runs the
// reset; under the gateway transport the BFF emails a link (token exchange stays on the BFF).

export const postRecoveryStart = (email: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxRecoveryStart(email) : gateway.postRecoveryStart(email);

export const postRecoveryResend = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxRecoveryResend() : gateway.postRecoveryResend();

export const postRecoveryPassword = (password: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxRecoveryPassword(password) : gateway.postRecoveryPassword(password);

// The emailed code exists only under okta_js: the gateway flow has no code to enter.
export const postRecoveryCode = (code: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxRecoveryCode(code) : Promise.resolve({ step: "failed" });

export const postRecoveryToken = (token: string): Promise<SigninStepResponse> =>
  gateway.postRecoveryToken(token);
