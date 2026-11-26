/**
 * okta-auth-js (Interaction Code / IDX, step mode) sign-in transport. Same
 * function shapes as signinApi; each returns the SigninStepResponse the
 * screens already use (see idxStepMapper).
 *
 * The BFF starts the attempt (staff handoff, attempt binding) and completes
 * it: on the last step auth-js is told not to redeem the interaction code
 * (`exchangeCodeForTokens: false`); the code and the PKCE verifier go to the
 * BFF, which redeems them and sets the session cookie. The browser never
 * requests or holds a token, and the password is passed straight to auth-js
 * and not kept here.
 *
 * Every auth-js, network or contract error resolves to `{ step: "failed" }`:
 * no unhandled rejection, no stuck spinner.
 */

import type { SigninStepResponse } from "@lasso/api-types";
import type { IdxTransaction, OktaAuth, ProceedOptions } from "@okta/okta-auth-js";
import { getOktaAuthClient } from "../../lib/signin/oktaAuthClient";
import { postCancelSignin, postOktaComplete, postOktaStart } from "../signinApi";
import {
  IDX_AUTHENTICATOR,
  IDX_METHOD,
  IDX_REMEDIATION,
  IDX_STATUS,
  currentRemediation,
  mapIdxTransaction,
  offeredAuthenticatorKeys,
  verificationData,
} from "./idxStepMapper";

// Asked on every IDX call, since any call can be the last one.
const NO_TOKENS = { exchangeCodeForTokens: false } as const;

// Which authenticator to pick when Okta asks to choose, in order. Password is
// the first factor, the email code the second (passkey: Task 4).
const SELECT_PREFERENCE = [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.EMAIL] as const;
// Guard against a policy that keeps asking (choose an authenticator, confirm
// the email method): at most this many automatic answers per user action.
const MAX_AUTO_STEPS = 3;

const failed = (): SigninStepResponse => ({ step: "failed" });

async function guarded(run: () => Promise<SigninStepResponse>): Promise<SigninStepResponse> {
  try {
    return await run();
  } catch {
    return failed();
  }
}

function proceed(client: OktaAuth, options: ProceedOptions): Promise<IdxTransaction> {
  return client.idx.proceed({ ...options, ...NO_TOKENS });
}

// Turns an IDX transaction into the next screen: completes a finished attempt
// at the BFF, answers "choose an authenticator" and "confirm the email
// method" itself, maps the rest.
async function settle(client: OktaAuth, tx: IdxTransaction): Promise<SigninStepResponse> {
  for (let autoSteps = 0; ; autoSteps++) {
    if (tx.interactionCode && String(tx.status) === IDX_STATUS.SUCCESS) {
      return complete(client, tx);
    }
    if (String(tx.status) !== IDX_STATUS.PENDING) {
      // Ended (locked, expired, cancelled): nothing left to resume.
      client.idx.clearTransactionMeta();
      return mapIdxTransaction(tx);
    }
    const remediation = currentRemediation(tx);
    if (remediation === IDX_REMEDIATION.VERIFICATION_DATA) {
      // Only the email method of the email authenticator is answered for the user.
      const data = verificationData(tx);
      const isEmail =
        data?.authenticatorKey === IDX_AUTHENTICATOR.EMAIL &&
        data.methodTypes.includes(IDX_METHOD.EMAIL);
      if (!isEmail || autoSteps >= MAX_AUTO_STEPS) return failed();
      tx = await proceed(client, {
        step: IDX_REMEDIATION.VERIFICATION_DATA,
        methodType: IDX_METHOD.EMAIL,
      });
      continue;
    }
    if (remediation !== IDX_REMEDIATION.SELECT_AUTHENTICATOR) {
      return mapIdxTransaction(tx);
    }
    const offered = offeredAuthenticatorKeys(tx);
    const choice = SELECT_PREFERENCE.find((key) => offered.includes(key));
    if (!choice || autoSteps >= MAX_AUTO_STEPS) return failed();
    tx = await proceed(client, {
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      authenticator: choice,
    });
  }
}

async function complete(client: OktaAuth, tx: IdxTransaction): Promise<SigninStepResponse> {
  try {
    const meta = tx.meta ?? client.idx.getSavedTransactionMeta();
    return await postOktaComplete({
      state: meta?.state ?? "",
      interactionCode: tx.interactionCode ?? "",
      codeVerifier: meta?.codeVerifier ?? "",
    });
  } finally {
    // The interaction code is single use: never resume from this transaction.
    client.idx.clearTransactionMeta();
  }
}

export const idxState = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return { step: "email" };
    // Read the saved transaction only: no remediation, so no new email is sent.
    return settle(client, await proceed(client, { autoRemediate: false }));
  });

export const idxIdentify = (email: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const start = await postOktaStart(email);
    if (start.step === "staff") return { step: "staff", redirectTo: start.redirectTo };
    if (!start.state) return failed();
    const client = getOktaAuthClient();
    // A transaction saved for an earlier (or another) user must not be reused.
    client.idx.clearTransactionMeta();
    let tx = await client.idx.start({ state: start.state, ...NO_TOKENS });
    if (currentRemediation(tx) === IDX_REMEDIATION.IDENTIFY) {
      tx = await proceed(client, { step: IDX_REMEDIATION.IDENTIFY, username: email });
    }
    return settle(client, tx);
  });

export const idxPassword = (password: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    return settle(
      client,
      await proceed(client, { step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, password }),
    );
  });

export const idxCode = (code: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    return settle(
      client,
      await proceed(client, {
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        verificationCode: code,
      }),
    );
  });

export const idxResendCode = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    return settle(client, await proceed(client, { resend: true }));
  });

// Best effort at Okta and the BFF; the saved transaction is always dropped so
// the user can start over. Never rejects.
export async function idxCancel(): Promise<void> {
  try {
    const client = getOktaAuthClient();
    try {
      await client.idx.cancel(NO_TOKENS);
    } catch {
      // Okta unreachable or the transaction already gone: nothing to cancel.
    } finally {
      client.idx.clearTransactionMeta();
    }
  } catch {
    // auth-js not configured: nothing saved either.
  }
  await postCancelSignin().catch(() => undefined);
}

const notImplemented = (): never => {
  throw new Error("okta_js passkey sign-in not implemented yet");
};

export const idxPasskeyOptions = (): Promise<SigninStepResponse> => notImplemented();
export const idxPasskeySignin = (
  _credential: Record<string, unknown>,
): Promise<SigninStepResponse> => notImplemented();
export const idxSwitchMethod = (_method: "password" | "passkey"): Promise<SigninStepResponse> =>
  notImplemented();
