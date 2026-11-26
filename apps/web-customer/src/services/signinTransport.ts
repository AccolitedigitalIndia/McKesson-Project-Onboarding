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
