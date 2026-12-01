/**
 * Sign-in transport switch. `gateway` talks to the BFF sign-in routes
 * (signinApi); `okta_js` runs okta-auth-js in the browser (oktaIdxTransport).
 * The choice is made per call, not at module load, so it can change in tests.
 */

import { WEB_ENV, type SigninStepResponse } from "@lasso/api-types";
import * as idx from "./signin/oktaIdxTransport";
import * as gateway from "./signinApi";

const useOktaJs = (): boolean => WEB_ENV.signinTransport === "okta_js";

export const fetchSigninState = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxState() : gateway.fetchSigninState();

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

// Invitation link and method choice (2.x).

export const postActivationStart = (token: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationStart(token) : gateway.postActivationStart(token);

export const postActivationVerify = (code: string): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationVerify(code) : gateway.postActivationVerify(code);

export const postActivationResend = (): Promise<SigninStepResponse> =>
  useOktaJs() ? idx.idxActivationResend() : gateway.postActivationResend();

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
