/**
 * Sign-in transport switch. `gateway` talks to the BFF sign-in routes
 * (signinApi); `okta_js` runs okta-auth-js in the browser (oktaIdxTransport).
 * The choice is made per call, not at module load, so it can change in tests.
 */

import { WEB_ENV, type SigninStepResponse } from "@mckesson/api-types";
import * as idx from "./signin/oktaIdxTransport";
import { ApiError } from "./onboardingApi";
import * as gateway from "./signinApi";

const useOktaJs = (): boolean => WEB_ENV.signinTransport === "okta_js";

export const fetchSigninState = async (): Promise<SigninStepResponse> => {
  if (!useOktaJs()) return gateway.fetchSigninState();
  const fromOkta = withLoginStep(await idx.idxState());
  if (fromOkta.step !== "email") return fromOkta;
  // No Okta attempt is in progress. After a lost passkey (3.11) the sign-in is finished and the
  // BFF holds it at 3.12 (a new passkey); only that step is read from the BFF, anything else
  // stays "start again at the email".
  // Cost: one extra BFF read each time the email step is loaded. An error is ignored on purpose
  // (no held login is the normal case, and the email step is still right if the BFF is down).
  const held = await gateway.fetchSigninState().catch(() => null);
  return held?.step === "replace_passkey" ? held : fromOkta;
};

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

// 3.11 "Can't use your passkey?": the password instead. With okta_js the BFF is told first (it
// only marks the attempt), then Okta moves on to the password. After the emailed code the BFF
// offers 3.12 below. If the BFF cannot be reached the sign-in still goes on, without the offer.
export const postPasskeyLost = async (): Promise<SigninStepResponse> => {
  if (!useOktaJs()) return gateway.postPasskeyLost();
  await gateway.postOktaLostPasskey().catch((e: unknown) => {
    // Degraded path: the customer still signs in, but will not be offered a new passkey (3.12).
    // Dev only, like the Okta step log (import.meta.env.DEV is false in a production build).
    if (import.meta.env.DEV) {
      console.warn("lost_passkey_mark_failed", {
        status: e instanceof ApiError ? e.status : undefined,
      });
    }
  });
  return idx.idxSwitchMethod("password");
};

// 3.12: a new passkey that replaces the lost one, or "Not now". Always the BFF's own routes: it
// holds the verified sign-in and talks to Okta's Management API (the browser holds no token).
export const postPasskeyReplaceOptions = gateway.postPasskeyReplaceOptions;
export const postPasskeyReplace = gateway.postPasskeyReplace;
export const postPasskeyReplaceSkip = gateway.postPasskeyReplaceSkip;

// Invitation link, Log In step, then three steps (2.x): create a password, set up a passkey,
// the emailed code.
//
// With okta_js the steps after the link come from Okta, which has no Log In step, so it is put
// in front here: until Continue, the state is the Log In step whenever Okta is on the password
// enrolment (or, for a policy that asks for the email first, on that code). Memory only: a
// reload goes straight to where Okta is.
let loginPending = false;
const BEHIND_LOGIN_STEP: readonly string[] = ["create_password", "enroll_mfa"];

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

// Continue on the Log In step: on to where Okta is (the password enrolment). Reads only.
export const postActivationContinue = async (): Promise<SigninStepResponse> => {
  if (!useOktaJs()) return gateway.postActivationContinue();
  loginPending = false;
  return idx.idxState();
};

// Step 1 of 3: the new password. Accepted: on to the passkey, with its creation options.
export const postActivationPassword = (password: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationPassword(password) : gateway.postActivationPassword(password);

// Step 2 of 3: fresh creation options (a refresh, or Try again), the new passkey, or going on
// without one when this device cannot create it.
export const postActivationPasskeyOptions = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationPasskeyOptions() : gateway.postActivationPasskeyOptions();

export const postActivationPasskey = (
  credential: Record<string, unknown>,
): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationPasskey(credential) : gateway.postActivationPasskey(credential);

export const postActivationSkipPasskey = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationSkipPasskey() : gateway.postActivationSkipPasskey();

// Step 3 of 3: the emailed code.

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
  useOktaJs()
    ? idx.idxRecoveryCode(code)
    : Promise.reject(new Error("the emailed code is only used with okta_js"));

export const postRecoveryToken = (token: string): Promise<SigninStepResponse> =>
  gateway.postRecoveryToken(token);
