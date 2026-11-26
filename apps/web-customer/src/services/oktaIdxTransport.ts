/**
 * okta-auth-js (interaction code / IDX) sign-in transport. Stubs until the
 * real implementation lands; every function throws.
 */

import type { SigninStepResponse } from "@lasso/api-types";

const notImplemented = (): never => {
  throw new Error("okta_js transport not implemented yet");
};

export const idxState = (): Promise<SigninStepResponse> => notImplemented();
export const idxIdentify = (_email: string): Promise<SigninStepResponse> => notImplemented();
export const idxPassword = (_password: string): Promise<SigninStepResponse> => notImplemented();
export const idxCode = (_code: string): Promise<SigninStepResponse> => notImplemented();
export const idxResendCode = (): Promise<SigninStepResponse> => notImplemented();
export const idxCancel = (): Promise<void> => notImplemented();
export const idxPasskeyOptions = (): Promise<SigninStepResponse> => notImplemented();
export const idxPasskeySignin = (
  _credential: Record<string, unknown>,
): Promise<SigninStepResponse> => notImplemented();
export const idxSwitchMethod = (
  _method: "password" | "passkey",
): Promise<SigninStepResponse> => notImplemented();
