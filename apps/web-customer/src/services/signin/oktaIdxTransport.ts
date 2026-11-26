/**
 * okta-auth-js (Interaction Code / IDX, step mode) sign-in transport. Same
 * function shapes as signinApi; each returns the SigninStepResponse the
 * screens already use (see idxStepMapper).
 *
 * The BFF starts the attempt (staff handoff, attempt binding) and completes
 * it: on the last step auth-js is told not to redeem the interaction code
 * (`exchangeCodeForTokens: false`); the code and the PKCE verifier go to the
 * BFF, which redeems them and sets the session cookie. The browser never
 * requests or holds a token, and the password and the passkey assertion are
 * passed straight to auth-js and not kept here.
 *
 * Every auth-js, network or contract error resolves to `{ step: "failed" }`:
 * no unhandled rejection, no stuck spinner.
 */

import type { SigninStepResponse } from "@lasso/api-types";
import {
  OktaAuth,
  crypto as oktaCrypto,
  type IdxTransaction,
  type ProceedOptions,
} from "@okta/okta-auth-js";
import { getOktaAuthClient } from "../../lib/signin/oktaAuthClient";
import { postCancelSignin, postOktaComplete, postOktaStart } from "../signinApi";
import {
  IDX_AUTHENTICATOR,
  IDX_METHOD,
  IDX_REMEDIATION,
  IDX_STATUS,
  challengedAuthenticatorKey,
  currentRemediation,
  mapIdxTransaction,
  offeredAuthenticatorKeys,
  passkeyFirst,
  passkeyRequestOptions,
  passkeyStep,
  verificationData,
} from "./idxStepMapper";

// Asked on every IDX call, since any call can be the last one.
const NO_TOKENS = { exchangeCodeForTokens: false } as const;

// Which authenticator to pick when Okta asks to choose, in order. Password is
// the first factor, the email code the second. The passkey is never picked for
// the user: offered as the first factor, the passkey screen shows
// (passkey-first) and the user chooses there.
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
    if (remediation !== IDX_REMEDIATION.SELECT_AUTHENTICATOR || passkeyFirst(tx)) {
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

// Read the saved transaction only: no remediation, so no new email is sent and
// no new passkey challenge is asked for.
function readSaved(client: OktaAuth): Promise<IdxTransaction> {
  return proceed(client, { autoRemediate: false });
}

export const idxState = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return { step: "email" };
    return settle(client, await readSaved(client));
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

// The passkey screen asks for the browser options: selects the passkey (unless
// Okta already challenges for it, e.g. a retry after a cancelled prompt) and
// returns the request options built from Okta's challenge data. The
// transaction is kept, so a cancelled prompt can still fall back to password.
export const idxPasskeyOptions = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    let tx = await readSaved(client);
    // Ended (locked, expired): settle clears it and maps.
    if (String(tx.status) !== IDX_STATUS.PENDING) return settle(client, tx);
    if (challengedAuthenticatorKey(tx) !== IDX_AUTHENTICATOR.WEBAUTHN) {
      if (!offeredAuthenticatorKeys(tx).includes(IDX_AUTHENTICATOR.WEBAUTHN)) return failed();
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.WEBAUTHN,
      });
    }
    const passkeyOptions = passkeyRequestOptions(tx);
    if (!passkeyOptions) {
      // Ended (locked, expired): settle clears it and maps. Anything else: failed.
      return String(tx.status) === IDX_STATUS.PENDING ? failed() : settle(client, tx);
    }
    return { ...passkeyStep(tx), passkeyOptions };
  });

// getPasskey() returns base64url strings. auth-js's own getAssertion turns a
// browser credential into the WebAuthn verification values Okta expects
// (clientData, authenticatorData, signatureData): decode with auth-js and let
// getAssertion encode, so the values are exactly what auth-js would send.
function assertionCredentials(credential: Record<string, unknown>) {
  const response = credential.response;
  if (typeof response !== "object" || response === null) return undefined;
  const { clientDataJSON, authenticatorData, signature } = response as Record<string, unknown>;
  if (
    typeof clientDataJSON !== "string" ||
    typeof authenticatorData !== "string" ||
    typeof signature !== "string" ||
    !clientDataJSON ||
    !authenticatorData ||
    !signature
  ) {
    return undefined;
  }
  const values = OktaAuth.webauthn.getAssertion({
    id: typeof credential.id === "string" ? credential.id : "",
    response: {
      clientDataJSON: oktaCrypto.base64UrlToBuffer(clientDataJSON),
      authenticatorData: oktaCrypto.base64UrlToBuffer(authenticatorData),
      signature: oktaCrypto.base64UrlToBuffer(signature),
    },
  } as unknown as PublicKeyCredential);
  // Only the three verification values: the credential id and user handle are
  // not inputs of Okta's challenge-authenticator form.
  return {
    clientData: values.clientData,
    authenticatorData: values.authenticatorData,
    signatureData: values.signatureData,
  };
}

export const idxPasskeySignin = (
  credential: Record<string, unknown>,
): Promise<SigninStepResponse> =>
  guarded(async () => {
    const credentials = assertionCredentials(credential);
    if (!credentials) return failed();
    const client = getOktaAuthClient();
    // Success completes at the BFF; a rejected assertion comes back as the
    // WebAuthn challenge with an error (passkey_failed), transaction kept.
    return settle(
      client,
      await proceed(client, { step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, credentials }),
    );
  });

// "Use password instead" / "use a passkey instead": select that authenticator.
// Already on it: show it again without selecting (auth-js does not reselect
// the current authenticator). Not offered: failed.
export const idxSwitchMethod = (method: "password" | "passkey"): Promise<SigninStepResponse> =>
  guarded(async () => {
    const key = method === "passkey" ? IDX_AUTHENTICATOR.WEBAUTHN : IDX_AUTHENTICATOR.PASSWORD;
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const tx = await readSaved(client);
    if (challengedAuthenticatorKey(tx) === key) return mapIdxTransaction(tx);
    if (!offeredAuthenticatorKeys(tx).includes(key)) return failed();
    return settle(
      client,
      await proceed(client, { step: IDX_REMEDIATION.SELECT_AUTHENTICATOR, authenticator: key }),
    );
  });
