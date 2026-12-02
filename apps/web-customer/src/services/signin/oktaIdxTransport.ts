/**
 * okta-auth-js (Interaction Code / IDX, step mode) sign-in transport. Same
 * function shapes as signinApi; each returns the SigninStepResponse the
 * screens already use (see idxStepMapper).
 *
 * The BFF starts the attempt (staff handoff, attempt binding) and completes
 * it: on the last step auth-js is told not to redeem the interaction code
 * (`exchangeCodeForTokens: false`); the code and the PKCE verifier go to the
 * BFF, which redeems them and sets the session cookie. The browser never
 * requests or holds a token, and the password and the passkey assertion and
 * attestation are passed straight to auth-js and not kept here.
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
import { ApiError } from "../onboardingApi";
import {
  postCancelSignin,
  postOktaActivationStart,
  postOktaComplete,
  postOktaRecoveryFinish,
  postOktaRecoveryStart,
  postOktaStart,
} from "../signinApi";
import {
  IDX_AUTHENTICATOR,
  IDX_METHOD,
  IDX_REMEDIATION,
  IDX_STATUS,
  activationChoiceOffered,
  challengedAuthenticatorKey,
  currentRemediation,
  emailCodeRemediation,
  emailEnrolled,
  enrolmentAfterPassword,
  enrollingAuthenticatorKey,
  activationEmail,
  hasIdxError,
  isActivationTokenRejection,
  isSessionExpired,
  isTooManyRequests,
  mapActivationTransaction,
  mapIdxTransaction,
  mapRecoveryTransaction,
  offeredAuthenticatorKeys,
  passkeyActivationData,
  passkeyFirst,
  passkeyRejected,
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
  } catch (err) {
    // Too many attempts is not a failure: the screens show "Too many attempts" for it
    // (useStepAction and the login screens read an ApiError 429). Everything else: failed.
    if (err instanceof ApiError && err.status === 429) throw err;
    return failed();
  }
}

// Okta limits wrong codes (live run, 2026-12-03: the sixth wrong code in one reset got HTTP 429,
// key oie.tooManyRequests). auth-js has no 429 handling of its own, so it can reach us as a thrown
// error carrying the status, or as an answer carrying the key: both become an ApiError 429.
function thrownStatus(err: unknown): number | undefined {
  const e = err as { status?: number; xhr?: { status?: number }; resp?: { status?: number } };
  return e?.status ?? e?.xhr?.status ?? e?.resp?.status;
}

async function proceed(client: OktaAuth, options: ProceedOptions): Promise<IdxTransaction> {
  let tx: IdxTransaction;
  try {
    tx = await client.idx.proceed({ ...options, ...NO_TOKENS });
  } catch (err) {
    if (thrownStatus(err) === 429) throw new ApiError(429);
    throw err;
  }
  if (isTooManyRequests(tx)) throw new ApiError(429);
  return tx;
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
    // A transaction started from an invitation link (auth-js keeps the token
    // in its own transaction meta) is read as an activation. Checked before
    // the read: auth-js clears the saved meta itself after a terminal success
    // or a cancel.
    const meta = client.idx.getSavedTransactionMeta();
    const isActivation = !!meta?.activationToken;
    const isRecovery = meta?.flow === RECOVERY_FLOW;
    const tx = await readSaved(client);
    if (isRecovery) return settleRecovery(client, tx);
    return isActivation ? settleActivation(client, tx) : settle(client, tx);
  });

export const idxIdentify = (email: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const start = await postOktaStart(email);
    if (start.step === "staff") return { step: "staff", redirectTo: start.redirectTo };
    if (start.step === "not_found") return { step: "not_found" };
    if (!start.state) return failed();
    const client = getOktaAuthClient();
    // A transaction saved for an earlier (or another) user must not be reused,
    // nor the memory of an earlier activation attempt.
    client.idx.clearTransactionMeta();
    // auth-js keeps the flow of an earlier recovery for the life of the page: start in the default.
    client.idx.setFlow(DEFAULT_FLOW);
    resetActivationChoice();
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
  resetActivationChoice();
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

// ---------------------------------------------------------------------------
// Activation (invitation link): the BFF starts the attempt (no email is known
// yet), auth-js starts Okta with the activation token, the screens set up a
// sign-in method. Completion goes through the same BFF route as sign-in.
// ---------------------------------------------------------------------------

// "Choose a different method" is not an Okta step: Okta stays on the
// enrolment it was on, with the method list still offered beside it. Whether
// the user went back, and whether the passkey already failed in this attempt,
// is kept here. Memory only: after a reload the enrolment Okta is on shows.
// `passwordSet` / `passkeySet`: Okta accepted the password or the new passkey
// in this attempt, so the email code that follows is the second step
// (enroll_mfa). Only flags, never the password or any passkey data.
const activationChoice = {
  back: false,
  passkeyFailed: false,
  passwordSet: false,
  passkeySet: false,
  // Wrong emailed codes in this attempt, for "Attempt n of 3". Okta does not report a count,
  // and its lockout policy (3 attempts) decides when the link is disabled; this only labels.
  wrongCodes: 0,
  // The invited person's email, as Okta names it, for the Log In step. Never persisted.
  email: undefined as string | undefined,
};

// Matches Okta's lockout policy for the emailed code (configured there, not here).
const MAX_CODE_ATTEMPTS = 3;

function resetActivationChoice(): void {
  activationChoice.back = false;
  activationChoice.passkeyFailed = false;
  activationChoice.passwordSet = false;
  activationChoice.passkeySet = false;
  activationChoice.wrongCodes = 0;
  activationChoice.email = undefined;
}

// The sign-in method (password or passkey) is saved in Okta in this attempt.
const methodSet = (): boolean => activationChoice.passwordSet || activationChoice.passkeySet;

// After the password, what Okta asks before the emailed code is answered for
// the user: choose the email (to enrol, or to answer one it already has) and
// confirm its email method. Once the emailed code is accepted (`codeAccepted`,
// only on the reply to a code submit), an optional authenticator offered with
// a skip is skipped: the password path is password, emailed code, done.
// Undefined: nothing to answer (map the transaction).
function secondStepAnswer(
  tx: IdxTransaction,
  codeAccepted: boolean,
  skipWhenEmailEnrolled: boolean,
): ProceedOptions | undefined {
  const remediation = currentRemediation(tx);
  if (
    remediation === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL ||
    remediation === IDX_REMEDIATION.SELECT_AUTHENTICATOR
  ) {
    if (offeredAuthenticatorKeys(tx, remediation).includes(IDX_AUTHENTICATOR.EMAIL)) {
      return { step: remediation, authenticator: IDX_AUTHENTICATOR.EMAIL };
    }
    const canSkip = tx.neededToProceed?.some(({ name }) => name === IDX_REMEDIATION.SKIP);
    // Skipped after an accepted code, or when the email is already enrolled and
    // Okta asks for nothing but optional authenticators (it sends no code then).
    const nothingLeftToAsk = codeAccepted || (skipWhenEmailEnrolled && emailEnrolled(tx));
    return nothingLeftToAsk &&
      remediation === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL &&
      canSkip
      ? { step: IDX_REMEDIATION.SKIP }
      : undefined;
  }
  if (
    remediation === IDX_REMEDIATION.VERIFICATION_DATA ||
    remediation === IDX_REMEDIATION.ENROLLMENT_DATA
  ) {
    const data = verificationData(tx, remediation);
    const isEmail =
      data?.authenticatorKey === IDX_AUTHENTICATOR.EMAIL &&
      data.methodTypes.includes(IDX_METHOD.EMAIL);
    return isEmail ? { step: remediation, methodType: IDX_METHOD.EMAIL } : undefined;
  }
  return undefined;
}

// Second step (after the password or the passkey): the emailed code. Shares the bound on
// automatic answers with settleActivation. Anything else ends the attempt.
async function settleSecondStep(
  client: OktaAuth,
  tx: IdxTransaction,
  autoSteps: number,
  codeAccepted: boolean,
  skipWhenEmailEnrolled: boolean,
): Promise<SigninStepResponse> {
  const answer = secondStepAnswer(tx, codeAccepted, skipWhenEmailEnrolled);
  if (answer) {
    if (autoSteps >= MAX_AUTO_STEPS) return failed();
    return settleActivation(client, await proceed(client, answer), {
      autoSteps: autoSteps + 1,
      codeAccepted,
      skipWhenEmailEnrolled,
    });
  }
  // Locked or not resumable as a second step (failed): settleActivation drops
  // the saved transaction, the user starts over from the link.
  return mapActivationTransaction(tx, { passwordSet: true });
}

function chooseMethod(): SigninStepResponse {
  return activationChoice.passkeyFailed
    ? { step: "choose_method", error: "passkey_failed" }
    : { step: "choose_method" };
}

// The passkey could not be set up (browser, or Okta said no): back to the
// choice with the passkey marked unavailable for the rest of this attempt.
function markPasskeyFailed(): SigninStepResponse {
  activationChoice.back = true;
  activationChoice.passkeyFailed = true;
  return chooseMethod();
}

// skipWhenEmailEnrolled: only the reply to the password submit sets it (the email
// is enrolled and Okta asks for nothing but optional authenticators: no code).
type SettleOptions = {
  autoSteps?: number;
  codeAccepted?: boolean;
  skipWhenEmailEnrolled?: boolean;
};

// Activation twin of settle(): completes a finished attempt at the BFF,
// enrols the email for the user when it is the only thing Okta offers (Email
// required before the method choice), maps the rest. Shares the bound on
// automatic answers. A failed result ends the attempt: the saved transaction
// (auth-js keeps the activation token in it, in sessionStorage) is dropped.
async function settleActivation(
  client: OktaAuth,
  tx: IdxTransaction,
  options: SettleOptions = {},
): Promise<SigninStepResponse> {
  const result = await settleActivationSteps(client, tx, options);
  if (result.step === "failed" || result.step === "verification_locked") {
    // Nothing to resume: a locked invitation needs a new link.
    client.idx.clearTransactionMeta();
    resetActivationChoice();
  }
  return result;
}

async function settleActivationSteps(
  client: OktaAuth,
  tx: IdxTransaction,
  {
    autoSteps: autoStepsSoFar = 0,
    codeAccepted = false,
    skipWhenEmailEnrolled = false,
  }: SettleOptions,
): Promise<SigninStepResponse> {
  for (let autoSteps = autoStepsSoFar; ; autoSteps++) {
    if (tx.interactionCode && String(tx.status) === IDX_STATUS.SUCCESS) {
      resetActivationChoice();
      return complete(client, tx);
    }
    if (String(tx.status) !== IDX_STATUS.PENDING) {
      // Ended (token rejected, locked, expired): nothing left to resume.
      const passwordSet = methodSet();
      client.idx.clearTransactionMeta();
      resetActivationChoice();
      return mapActivationTransaction(tx, { passwordSet });
    }
    if (methodSet() || enrolmentAfterPassword(tx)) {
      return settleSecondStep(client, tx, autoSteps, codeAccepted, skipWhenEmailEnrolled);
    }
    if (
      currentRemediation(tx) === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL &&
      !activationChoiceOffered(tx)
    ) {
      const offered = offeredAuthenticatorKeys(tx, IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL);
      if (!offered.includes(IDX_AUTHENTICATOR.EMAIL) || autoSteps >= MAX_AUTO_STEPS) {
        return failed();
      }
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
      });
      continue;
    }
    const result = mapActivationTransaction(tx);
    if (
      result.step === "invitation_expired" ||
      result.step === "existing_account" ||
      result.step === "verification_locked"
    ) {
      // Not resumed as an activation: a new link, or sign in from /login.
      client.idx.clearTransactionMeta();
      resetActivationChoice();
      return result;
    }
    if (result.step === "choose_method" && result.error === "passkey_failed") {
      // Okta rejected the new passkey (also when read again after a reload).
      markPasskeyFailed();
    }
    const enrolling = result.step === "create_password" || result.step === "create_passkey";
    if (
      result.step === "choose_method" ||
      (enrolling && activationChoice.back && activationChoiceOffered(tx))
    ) {
      return chooseMethod();
    }
    return result;
  }
}

export const idxActivationStart = (token: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    resetActivationChoice();
    const start = await postOktaActivationStart();
    if (start.step !== "idx" || !start.state) return failed();
    const client = getOktaAuthClient();
    // A transaction saved for an earlier link or another user must not be reused.
    client.idx.clearTransactionMeta();
    // auth-js keeps the flow of an earlier recovery for the life of the page: start in the default.
    client.idx.setFlow(DEFAULT_FLOW);
    // The token goes to auth-js only (its /interact call); this module does
    // not keep it. auth-js itself keeps it in its saved transaction meta (in
    // sessionStorage) until the flow ends or is cancelled.
    let tx: IdxTransaction;
    try {
      tx = await client.idx.start({ activationToken: token, state: start.state, ...NO_TOKENS });
    } catch (err) {
      // Okta's /interact refused the token (HTTP 400): the used/expired link
      // screen. Any other error (network, CORS, 5xx, 429) stays failed.
      if (!isActivationTokenRejection(err)) throw err;
      client.idx.clearTransactionMeta();
      resetActivationChoice();
      return { step: "invitation_expired" };
    }
    activationChoice.email = activationEmail(tx);
    return settleActivation(client, tx);
  });

// The invited email Okta named when the link was opened, if it did and the attempt lives.
export const idxActivationEmail = (): string | undefined => activationChoice.email;

// The one emailed code (enroll_mfa), normally after the sign-in method; a policy that
// asks for the email first shows it before the method choice. Either to enrol the email or
// to answer an email Okta already has.
const submitEmailCode = (code: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const tx = await readSaved(client);
    const step = emailCodeRemediation(tx);
    // Not on an email code step: show where the attempt really is.
    if (!step || String(tx.status) !== IDX_STATUS.PENDING) return settleActivation(client, tx);
    const next = await proceed(client, { step, verificationCode: code });
    // Okta moved past the email code step: the code was accepted.
    const codeAccepted =
      String(next.status) === IDX_STATUS.PENDING && emailCodeRemediation(next) === undefined;
    const result = await settleActivation(client, next, { codeAccepted });
    if (result.error !== "invalid_code") return result;
    activationChoice.wrongCodes += 1;
    return { ...result, attempt: activationChoice.wrongCodes, maxAttempts: MAX_CODE_ATTEMPTS };
  });

const resendEmailCode = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const tx = await readSaved(client);
    // Not on an email code step: show where the attempt really is, send nothing.
    if (!emailCodeRemediation(tx) || String(tx.status) !== IDX_STATUS.PENDING) {
      return settleActivation(client, tx);
    }
    return settleActivation(client, await proceed(client, { resend: true }));
  });

// 2.8: the new password goes to Okta (its password enrolment). Okta enforces
// its policy: a rejection stays on the screen with the rules it named.
// Accepted: Okta moves on to the email (answered for the user) and sends the
// 6-digit code, the second step. The password is passed to auth-js only.
export const idxActivationPassword = (password: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const current = await readSaved(client);
    // Not on the password enrolment: show where the attempt really is.
    if (
      String(current.status) !== IDX_STATUS.PENDING ||
      enrollingAuthenticatorKey(current) !== IDX_AUTHENTICATOR.PASSWORD
    ) {
      return settleActivation(client, current);
    }
    const tx = await proceed(client, { step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR, password });
    // Okta moved past the password enrolment: the password is saved there. A
    // pending reply with an error is not that (no email code is asked for on it).
    const pendingError = String(tx.status) === IDX_STATUS.PENDING && hasIdxError(tx);
    if (enrollingAuthenticatorKey(tx) !== IDX_AUTHENTICATOR.PASSWORD && !pendingError) {
      activationChoice.passwordSet = true;
    }
    return settleActivation(client, tx, { skipWhenEmailEnrolled: true });
  });

// 2.9: the emailed code that finishes the password path; the last one
// completes at the BFF (account_ready). Resend keeps the same screen.
export const idxActivationMfa = submitEmailCode;
export const idxActivationMfaResend = resendEmailCode;

// Base64url for the JSON options createPasskey (src/lib/webauthn.ts) takes.
const toBase64Url = (buffer: BufferSource): string =>
  oktaCrypto.base64ToBase64Url(oktaCrypto.bufferToBase64Url(buffer)) as string;

// auth-js builds the browser creation options from Okta's activation data
// (challenge, rp, user, algorithms, attestation, authenticator selection, and
// excludeCredentials from the enrolled passkeys) as buffers; createPasskey
// takes the same fields as base64url strings.
function passkeyCreationOptions(
  data: NonNullable<ReturnType<typeof passkeyActivationData>>,
): Record<string, unknown> {
  const { publicKey } = OktaAuth.webauthn.buildCredentialCreationOptions(
    data.activationData,
    data.enrollments,
  );
  if (!publicKey) throw new Error("no creation options");
  return {
    challenge: toBase64Url(publicKey.challenge),
    rp: publicKey.rp,
    user: {
      id: toBase64Url(publicKey.user.id),
      name: publicKey.user.name,
      displayName: publicKey.user.displayName,
    },
    pubKeyCredParams: publicKey.pubKeyCredParams,
    ...(publicKey.attestation && { attestation: publicKey.attestation }),
    ...(publicKey.authenticatorSelection && {
      authenticatorSelection: publicKey.authenticatorSelection,
    }),
    excludeCredentials: (publicKey.excludeCredentials ?? []).map((credential) => ({
      type: credential.type,
      id: toBase64Url(credential.id),
    })),
  };
}

// 2.6: enrol the chosen method. Already enrolling it (a refresh, or the passkey
// screen asking again for options): shown again without selecting (auth-js
// does not reselect the current authenticator). The passkey not offered while
// the method list is (the screen cannot know what the policy offers): back to
// the choice with the passkey unavailable, so the password still works.
// Anything else not offered: failed.
export const idxActivationMethod = (method: "passkey" | "password"): Promise<SigninStepResponse> =>
  guarded(async () => {
    const key = method === "passkey" ? IDX_AUTHENTICATOR.WEBAUTHN : IDX_AUTHENTICATOR.PASSWORD;
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    activationChoice.back = false;
    let tx = await readSaved(client);
    if (String(tx.status) !== IDX_STATUS.PENDING) return settleActivation(client, tx);
    if (enrollingAuthenticatorKey(tx) !== key) {
      if (
        !offeredAuthenticatorKeys(tx, IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL).includes(key)
      ) {
        return method === "passkey" && activationChoiceOffered(tx) ? markPasskeyFailed() : failed();
      }
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: key,
      });
    }
    const data = passkeyActivationData(tx);
    const result = await settleActivation(client, tx);
    if (result.step !== "create_passkey") return result;
    // No activation data from Okta: no passkey screen without options.
    return data ? { ...result, passkeyOptions: passkeyCreationOptions(data) } : failed();
  });

// 2.7/2.8 "Choose a different method" (and 2.10, the browser cannot create a
// passkey): back to the choice, if Okta still offers it. Nothing is sent to
// Okta; the next choice selects from the list it offers.
export const idxActivationBack = (passkeyUnavailable: boolean): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const tx = await readSaved(client);
    if (String(tx.status) !== IDX_STATUS.PENDING) return settleActivation(client, tx);
    if (!activationChoiceOffered(tx)) return failed();
    if (passkeyUnavailable) return markPasskeyFailed();
    activationChoice.back = true;
    return chooseMethod();
  });

// createPasskey() returns base64url strings. auth-js's own getAttestation
// turns a browser credential into the WebAuthn enrolment values Okta expects
// (clientData, attestation, transports as the JSON text of getTransports()):
// decode with auth-js and let getAttestation encode, so the values are exactly
// what auth-js would send. Malformed (a field missing, not a string, not
// base64url, transports not a list of strings): undefined, never sent.
function attestationCredentials(
  credential: Record<string, unknown>,
): { clientData: string; attestation: string; transports?: string } | undefined {
  const response = credential.response;
  if (typeof response !== "object" || response === null) return undefined;
  const { clientDataJSON, attestationObject, transports } = response as Record<string, unknown>;
  if (
    typeof clientDataJSON !== "string" ||
    typeof attestationObject !== "string" ||
    !clientDataJSON ||
    !attestationObject
  ) {
    return undefined;
  }
  if (
    transports !== undefined &&
    !(Array.isArray(transports) && transports.every((value) => typeof value === "string"))
  ) {
    return undefined;
  }
  const browserTransports = (transports ?? []) as string[];
  try {
    const values = OktaAuth.webauthn.getAttestation({
      // The credential id is not an input of Okta's passkey enrolment form.
      id: "",
      response: {
        clientDataJSON: oktaCrypto.base64UrlToBuffer(clientDataJSON),
        attestationObject: oktaCrypto.base64UrlToBuffer(attestationObject),
        // No transports from the browser: none sent, as auth-js does when the
        // browser has no getTransports().
        ...(browserTransports.length ? { getTransports: () => browserTransports } : {}),
      },
    } as unknown as PublicKeyCredential);
    if (!values.clientData || !values.attestation) return undefined;
    return {
      clientData: values.clientData,
      attestation: values.attestation,
      ...(values.transports ? { transports: values.transports } : {}),
    };
  } catch {
    // Not base64url.
    return undefined;
  }
}

// 2.7: register the new passkey with Okta (its webauthn enrolment).
// - Accepted and done: completes at the BFF (account_ready).
// - Accepted, Okta still requires the email: the emailed code as the second
//   step (enroll_mfa), answered like the password path's.
// - Okta says no (the passkey enrolment again, with or without an error), a
//   malformed credential (never sent) or auth-js throwing on the submit: back
//   to the choice with the passkey unavailable, transaction kept so the
//   password still works. No method list to go back to: failed.
// A cancelled browser prompt never gets here (the screen offers a retry).
// The credential goes to auth-js only and is not kept.
export const idxActivationPasskey = (
  credential: Record<string, unknown>,
): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const credentials = attestationCredentials(credential);
    if (!credentials) return markPasskeyFailed();
    const current = await readSaved(client);
    // Not on the passkey enrolment: show where the attempt really is.
    if (
      String(current.status) !== IDX_STATUS.PENDING ||
      enrollingAuthenticatorKey(current) !== IDX_AUTHENTICATOR.WEBAUTHN
    ) {
      return settleActivation(client, current);
    }
    let tx: IdxTransaction;
    try {
      tx = await proceed(client, { step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR, credentials });
    } catch {
      return markPasskeyFailed();
    }
    if (
      String(tx.status) === IDX_STATUS.PENDING &&
      enrollingAuthenticatorKey(tx) === IDX_AUTHENTICATOR.WEBAUTHN
    ) {
      const mapped = mapActivationTransaction(tx);
      // No error, but still asked for the passkey: not accepted either.
      const result = mapped.step === "create_passkey" ? passkeyRejected(tx) : mapped;
      if (result.step === "choose_method") return markPasskeyFailed();
      // Locked, or nothing to go back to: start over from the link.
      client.idx.clearTransactionMeta();
      resetActivationChoice();
      return result;
    }
    // Okta moved past the passkey enrolment without an error: the passkey is
    // saved there. An error reply is not that: no email code is asked for on it.
    if (String(tx.status) === IDX_STATUS.PENDING && !hasIdxError(tx)) {
      activationChoice.passkeySet = true;
    }
    return settleActivation(client, tx);
  });

// --- Password recovery (3.6 to 3.10) -----------------------------------------------------------
//
// Okta emails a code; the customer enters it, then sets the new password. The reset never signs
// the user in: the interaction code is NOT redeemed, the transaction is dropped, and the BFF is
// told (finish), which ends the user's sessions. The next sign-in therefore asks for the
// password and the emailed code (MFA).

const RECOVERY_FLOW = "recoverPassword";
// auth-js keeps the last flow for the life of the page, even after the transaction is cleared
// (live run, 2026-12-02): anything that starts a sign-in or an activation must set this first.
const DEFAULT_FLOW = "default";
// Okta's action on the current-password challenge that starts the reset (live run, 2026-12-02).
const RECOVER_ACTION = "currentAuthenticatorEnrollment-recover";

// A recovery is over (done, expired, or left): drop the transaction AND the flow, so the next
// sign-in in this page is not saved, or read back, as a recovery.
function endRecovery(client: OktaAuth): void {
  client.idx.clearTransactionMeta();
  client.idx.setFlow(DEFAULT_FLOW);
}

async function settleRecovery(client: OktaAuth, tx: IdxTransaction): Promise<SigninStepResponse> {
  for (let autoSteps = 0; ; autoSteps++) {
    if (isSessionExpired(tx)) {
      // The reset ran out of time at Okta, whatever the status says: nothing to resume.
      endRecovery(client);
      return { step: "reset_expired" };
    }
    if (String(tx.status) === IDX_STATUS.SUCCESS) {
      // Reset done. Never resume from, or redeem, this transaction.
      endRecovery(client);
      return postOktaRecoveryFinish();
    }
    if (String(tx.status) !== IDX_STATUS.PENDING) {
      endRecovery(client);
      return mapRecoveryTransaction(tx);
    }
    const remediation = currentRemediation(tx);
    if (remediation === IDX_REMEDIATION.VERIFICATION_DATA) {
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
    if (remediation === IDX_REMEDIATION.SELECT_AUTHENTICATOR) {
      // Recovery goes through the email; any other offer is not answered for the user.
      if (
        !offeredAuthenticatorKeys(tx).includes(IDX_AUTHENTICATOR.EMAIL) ||
        autoSteps >= MAX_AUTO_STEPS
      ) {
        return failed();
      }
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
      });
      continue;
    }
    return mapRecoveryTransaction(tx);
  }
}

export const idxRecoveryStart = (email: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const start = await postOktaRecoveryStart(email);
    if (start.step === "staff") return { step: "staff", redirectTo: start.redirectTo };
    if (start.step === "not_found") return { step: "not_found" };
    if (!start.state) return failed();
    const client = getOktaAuthClient();
    // A transaction saved for an earlier (or another) user must not be reused.
    client.idx.clearTransactionMeta();
    resetActivationChoice();
    let tx = await client.idx.start({ flow: RECOVERY_FLOW, state: start.state, ...NO_TOKENS });
    // Live run (2026-12-02): the recovery flow opens on `identify` (older orgs: `identify-recovery`).
    const first = currentRemediation(tx);
    if (first === IDX_REMEDIATION.IDENTIFY || first === IDX_REMEDIATION.IDENTIFY_RECOVERY) {
      tx = await proceed(client, { step: first, username: email });
    }
    // Then Okta asks for the CURRENT password and offers the "forgot it" action: take it. That
    // moves Okta on to the email (confirm the method, then the code).
    if (
      currentRemediation(tx) === IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR &&
      tx.actions?.[RECOVER_ACTION]
    ) {
      // Through proceed, not by calling the action: that way the answer is a transaction and the
      // saved one moves on too (calling it directly leaves the saved transaction one step behind).
      tx = await proceed(client, { actions: [RECOVER_ACTION] });
    }
    return settleRecovery(client, tx);
  });

export const idxRecoveryCode = (code: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    return settleRecovery(
      client,
      await proceed(client, {
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        verificationCode: code,
      }),
    );
  });

export const idxRecoveryResend = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    return settleRecovery(client, await proceed(client, { resend: true }));
  });

export const idxRecoveryPassword = (password: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    const tx = await proceed(client, { step: IDX_REMEDIATION.RESET_AUTHENTICATOR, password });
    // Okta took the password (no error message): the reset is done, whatever it asks next. Close
    // it at the BFF now; /finish re-checks Okta, and the transaction is never resumed or redeemed.
    if (!hasIdxError(tx) && String(tx.status) !== IDX_STATUS.TERMINAL) {
      endRecovery(client);
      return postOktaRecoveryFinish();
    }
    return settleRecovery(client, tx);
  });
