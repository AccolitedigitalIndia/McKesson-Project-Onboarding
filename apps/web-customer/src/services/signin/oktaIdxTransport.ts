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

import type { SigninStepResponse } from "@mckesson/api-types";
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
  challengedAuthenticatorKey,
  currentRemediation,
  errorMessageKeys,
  emailCodeRemediation,
  emailEnrolled,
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
  onEnrolment,
  passkeyActivationData,
  passkeyEnrolled,
  passwordEnrolled,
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

// Dev only (import.meta.env.DEV, false in a production build): nothing reaches a deployed user's
// console. Same switch as the dev routes and the 503 hint.
function devWarn(event: string, fields: Record<string, unknown>): void {
  if (import.meta.env.DEV) console.warn(event, fields);
}

// Why a step ended on the generic "couldn't sign you in" screen. Okta decides the next step from
// the org's settings (authenticators, policies), so a changed org shows up here first. Only
// names go in: the step, the status, the offered authenticator keys and Okta's message keys.
// Never the email, a code, a token or a state handle.
function logUnhandledStep(context: string, tx: IdxTransaction): void {
  devWarn("okta_idx_unhandled_step", {
    context,
    status: String(tx.status),
    remediation: currentRemediation(tx),
    offeredAuthenticators: offeredAuthenticatorKeys(tx),
    messageKeys: errorMessageKeys(tx.messages),
  });
}

async function guarded(
  run: () => Promise<SigninStepResponse>,
  // Statuses the caller's screen shows itself. Too many attempts is not a failure: the screens
  // show "Too many attempts" for it (useStepAction and the login screens read an ApiError 429).
  // Everything else: failed.
  rethrow: readonly number[] = [429],
): Promise<SigninStepResponse> {
  try {
    return await run();
  } catch (err) {
    if (err instanceof ApiError && rethrow.includes(err.status)) throw err;
    devWarn("okta_idx_call_failed", {
      error: err instanceof Error ? err.name : typeof err,
      status: thrownStatus(err),
    });
    return failed();
  }
}

// Okta limits wrong codes (live run, 2026-12-03: the sixth wrong code in one reset got HTTP 429,
// key oie.tooManyRequests). auth-js has no 429 handling of its own, so it can reach us as a thrown
// error carrying the status, or as an answer carrying the key: both become an ApiError 429.
function statusOf(value: unknown): number | undefined {
  if (typeof value !== "object" || value === null || !("status" in value)) return undefined;
  return typeof value.status === "number" ? value.status : undefined;
}

function thrownStatus(err: unknown): number | undefined {
  const holder = (key: string): unknown =>
    typeof err === "object" && err !== null && key in err
      ? (err as Record<string, unknown>)[key]
      : undefined;
  return statusOf(err) ?? statusOf(holder("xhr")) ?? statusOf(holder("resp"));
}

// Opening an attempt is throttled by Okta too: a 429 here is "too many attempts", not "failed".
async function startIdx(
  client: OktaAuth,
  options: Parameters<OktaAuth["idx"]["start"]>[0],
): Promise<IdxTransaction> {
  let tx: IdxTransaction;
  try {
    tx = await client.idx.start({ ...options, ...NO_TOKENS });
  } catch (err) {
    if (thrownStatus(err) === 429) throw new ApiError(429);
    throw err;
  }
  if (isTooManyRequests(tx)) throw new ApiError(429);
  return tx;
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
      if (!isEmail || autoSteps >= MAX_AUTO_STEPS) {
        logUnhandledStep("signin_verification_data", tx);
        return failed();
      }
      tx = await proceed(client, {
        step: IDX_REMEDIATION.VERIFICATION_DATA,
        methodType: IDX_METHOD.EMAIL,
      });
      continue;
    }
    if (onEnrolment(tx)) {
      // Okta asks for a sign-in method to be set up during a sign-in: an account whose factors
      // were reset (reactivated after a deactivate, MPL344-D1) has only its email left. The
      // activation screens do that set-up (password, then passkey); their steps read the saved
      // transaction only, so they carry on from here. No passkey options (settle also serves
      // state reads, and they hold the user's name): the passkey screen asks for them itself.
      return settleActivation(client, tx, { autoSteps, passkeyOptions: false });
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
    // No passkey options on a state read (they hold the user's name): the passkey
    // screen asks for them itself.
    return isActivation
      ? settleActivation(client, tx, { passkeyOptions: false })
      : settle(client, tx);
  });

// A 422 from /auth/signin/okta/start means the backend refused the email's form (for example a
// reserved domain such as .invalid, which the page's own check accepts): the email screen shows
// "Enter a valid email address." next to the field, not the failure page.
export const idxIdentify = (email: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const start = await postOktaStart(email);
    // Only the start call above may answer 422 "the email's form is refused". Anything after it
    // is a failure of its own: an inner guard turns a later 422 into `failed` (429 still passes).
    return guarded(() => identifyAfterStart(email, start));
  }, [429, 422]);

async function identifyAfterStart(
  email: string,
  start: Awaited<ReturnType<typeof postOktaStart>>,
): Promise<SigninStepResponse> {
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
  // max_age "0": Okta authenticates again even when its own session (left by any earlier Okta
  // sign-in; it cannot be closed from the browser) is still alive. Sign-in only. A string:
  // auth-js drops a falsy maxAge.
  let tx = await startIdx(client, { state: start.state, maxAge: "0" });
  if (currentRemediation(tx) === IDX_REMEDIATION.IDENTIFY) {
    tx = await proceed(client, { step: IDX_REMEDIATION.IDENTIFY, username: email });
  }
  return settle(client, tx);
}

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

// Activation is three steps, in this order whatever order Okta offers them in:
// the password, then the passkey, then the email code. Okta offers what is
// left to enrol as a list (select-authenticator-enroll); the transport picks
// from it for the user. Kept here, memory only (after a reload, Okta's list of
// enrolled authenticators says how far the attempt got):
// `passwordSet` / `passkeySet`: Okta accepted the password or the new passkey
// in this attempt. `passkeySkipped`: this device cannot create a passkey and
// the customer went on without one. `passkeyFailed`: the last passkey attempt
// failed (shown on the passkey step). Only flags, never the password or any
// passkey data.
const activationChoice = {
  passwordSet: false,
  passkeySet: false,
  passkeySkipped: false,
  passkeyFailed: false,
  // Wrong emailed codes in this attempt, for "Attempt n of 3". Okta does not report a count,
  // and its lockout policy (3 attempts) decides when the link is disabled; this only labels.
  wrongCodes: 0,
  // The invited person's email, as Okta names it, for the Log In step. Never persisted.
  email: undefined as string | undefined,
};

// Matches Okta's lockout policy for the emailed code (configured there, not here).
const MAX_CODE_ATTEMPTS = 3;

function resetActivationChoice(): void {
  activationChoice.passwordSet = false;
  activationChoice.passkeySet = false;
  activationChoice.passkeySkipped = false;
  activationChoice.passkeyFailed = false;
  activationChoice.wrongCodes = 0;
  activationChoice.email = undefined;
}

// Step 1 is done: the password is saved in Okta (in this attempt, or before a reload).
const passwordDone = (tx: IdxTransaction): boolean =>
  activationChoice.passwordSet || passwordEnrolled(tx);

// Steps 1 and 2 are done: only the email code is left.
const setupDone = (tx: IdxTransaction): boolean =>
  passwordDone(tx) &&
  (activationChoice.passkeySet || activationChoice.passkeySkipped || passkeyEnrolled(tx));

// Steps 1 and 2 were done in this attempt (not read from Okta's enrolments, which an active
// account opening an old link also has): whatever Okta asks next belongs to the code step.
const setupDoneHere = (): boolean =>
  activationChoice.passwordSet && (activationChoice.passkeySet || activationChoice.passkeySkipped);

// Okta offers a skip (it only does when nothing it still offers is required).
const canSkip = (tx: IdxTransaction): boolean =>
  !!tx.neededToProceed?.some(({ name }) => name === IDX_REMEDIATION.SKIP);

// What Okta asks before the emailed code is answered for the user: choose the
// email (to enrol, or to answer one it already has) and confirm its email
// method. Once the emailed code is accepted (`codeAccepted`, only on the reply
// to a code submit), an optional authenticator offered with a skip is
// skipped: nothing but the code is left once the password and passkey are
// done. Undefined: nothing to answer (map the transaction).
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
    // Skipped after an accepted code, or when the email is already enrolled and
    // Okta asks for nothing but optional authenticators (it sends no code then).
    const nothingLeftToAsk = codeAccepted || (skipWhenEmailEnrolled && emailEnrolled(tx));
    return nothingLeftToAsk &&
      remediation === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL &&
      canSkip(tx)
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

// Step 3 (after the password and passkey): the emailed code. Shares the bound on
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
  // Locked or not resumable as the code step (failed): settleActivation drops
  // the saved transaction, the user starts over from the link.
  return mapActivationTransaction(tx, { setupDone: true });
}

// Which authenticator to enrol next from Okta's list, before the code step:
// the password first; after it, the passkey (unless skipped); with neither
// offered, the email (a policy that asks for the email first). Undefined:
// nothing usable offered.
function nextEnrolment(tx: IdxTransaction): string | undefined {
  const offered = offeredAuthenticatorKeys(tx, IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL);
  if (!passwordDone(tx) && offered.includes(IDX_AUTHENTICATOR.PASSWORD)) {
    return IDX_AUTHENTICATOR.PASSWORD;
  }
  if (
    passwordDone(tx) &&
    !activationChoice.passkeySkipped &&
    offered.includes(IDX_AUTHENTICATOR.WEBAUTHN)
  ) {
    return IDX_AUTHENTICATOR.WEBAUTHN;
  }
  return offered.includes(IDX_AUTHENTICATOR.EMAIL) ? IDX_AUTHENTICATOR.EMAIL : undefined;
}

// The passkey could not be set up (browser, or Okta said no): the passkey step
// with the failure, so the screen offers a retry or going on without one.
function markPasskeyFailed(): SigninStepResponse {
  activationChoice.passkeyFailed = true;
  return { step: "create_passkey", error: "passkey_failed" };
}

// skipWhenEmailEnrolled: only the replies to the password, passkey and skip submits set it
// (the email is enrolled and Okta asks for nothing but optional authenticators: no code).
// passkeyOptions: add the creation options to the passkey step (not on a state read).
type SettleOptions = {
  autoSteps?: number;
  codeAccepted?: boolean;
  skipWhenEmailEnrolled?: boolean;
  passkeyOptions?: boolean;
};

// Activation twin of settle(): completes a finished attempt at the BFF, picks
// the next authenticator to enrol for the user (password, passkey, email),
// maps the rest and adds the passkey options. Shares the bound on automatic
// answers. A failed result ends the attempt: the saved transaction (auth-js
// keeps the activation token in it, in sessionStorage) is dropped.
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
    passkeyOptions = true,
  }: SettleOptions,
): Promise<SigninStepResponse> {
  for (let autoSteps = autoStepsSoFar; ; autoSteps++) {
    if (tx.interactionCode && String(tx.status) === IDX_STATUS.SUCCESS) {
      resetActivationChoice();
      return complete(client, tx);
    }
    if (String(tx.status) !== IDX_STATUS.PENDING) {
      // Ended (token rejected, locked, expired): nothing left to resume.
      const done = setupDone(tx);
      client.idx.clearTransactionMeta();
      resetActivationChoice();
      return mapActivationTransaction(tx, { setupDone: done });
    }
    if (setupDoneHere() || (onEnrolment(tx) && setupDone(tx))) {
      return settleSecondStep(client, tx, autoSteps, codeAccepted, skipWhenEmailEnrolled);
    }
    if (currentRemediation(tx) === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL) {
      // A list that comes with an error is never answered for the user.
      const next = nextEnrolment(tx);
      if (!next || hasIdxError(tx) || autoSteps >= MAX_AUTO_STEPS) return failed();
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: next,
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
    if (result.step === "create_passkey") {
      // Okta rejected the new passkey (also when read again after a reload).
      if (result.error === "passkey_failed") markPasskeyFailed();
      const step: SigninStepResponse = activationChoice.passkeyFailed
        ? { step: "create_passkey", error: "passkey_failed" }
        : { step: "create_passkey" };
      if (!passkeyOptions) return step;
      // The screen needs the creation options from Okta's activation data.
      const data = passkeyActivationData(tx);
      if (!data) return step.error ? step : failed();
      return { ...step, passkeyOptions: passkeyCreationOptions(data) };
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
      tx = await startIdx(client, { activationToken: token, state: start.state });
    } catch (err) {
      // Okta's /interact refused the token (HTTP 400): the used/expired link
      // screen. A 429 is "too many attempts"; any other error (network, CORS, 5xx) stays failed.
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

// 2.8, step 1 of 3: the new password goes to Okta (its password enrolment).
// Okta enforces its policy: a rejection stays on the screen with the rules it
// named. Accepted: on to the passkey (selected for the user, with its creation
// options), or to the email code when Okta offers no passkey. The password is
// passed to auth-js only.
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

// 2.7, step 2 of 3: the passkey screen asks for creation options (a refresh,
// or Try again). Already enrolling the passkey: Okta's activation data again.
// On the list with the passkey offered: select it. Anywhere else: show where
// the attempt really is.
export const idxActivationPasskeyOptions = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    let tx = await readSaved(client);
    if (String(tx.status) !== IDX_STATUS.PENDING) return settleActivation(client, tx);
    if (
      enrollingAuthenticatorKey(tx) !== IDX_AUTHENTICATOR.WEBAUTHN &&
      currentRemediation(tx) === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL &&
      offeredAuthenticatorKeys(tx, IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL).includes(
        IDX_AUTHENTICATOR.WEBAUTHN,
      )
    ) {
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: IDX_AUTHENTICATOR.WEBAUTHN,
      });
    }
    return settleActivation(client, tx);
  });

// 2.10 "Continue without a passkey" (this device cannot create one, or it
// failed): select the email instead from Okta's list (still offered beside the
// passkey enrolment), or skip the optional passkey when Okta offers only that.
// Needs the passkey to be optional in Okta's enrollment policy; when it is
// required there is nothing to choose: failed.
export const idxActivationSkipPasskey = (): Promise<SigninStepResponse> =>
  guarded(async () => {
    const client = getOktaAuthClient();
    if (!client.idx.canProceed()) return failed();
    const current = await readSaved(client);
    if (String(current.status) !== IDX_STATUS.PENDING || !passwordDone(current)) {
      return settleActivation(client, current);
    }
    const offered = offeredAuthenticatorKeys(current, IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL);
    let answer: ProceedOptions;
    if (offered.includes(IDX_AUTHENTICATOR.EMAIL)) {
      answer = {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
      };
    } else if (canSkip(current)) {
      answer = { step: IDX_REMEDIATION.SKIP };
    } else if (
      currentRemediation(current) !== IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL &&
      enrollingAuthenticatorKey(current) !== IDX_AUTHENTICATOR.WEBAUTHN
    ) {
      // Okta already moved on (a second tab, a late response): the email is not on offer and
      // there is no skip, but that is not a failure. Show where the activation really is.
      return settleActivation(client, current);
    } else {
      return failed();
    }
    activationChoice.passkeySkipped = true;
    activationChoice.passkeyFailed = false;
    return settleActivation(client, await proceed(client, answer), {
      skipWhenEmailEnrolled: true,
    });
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

// 2.7, step 2 of 3: register the new passkey with Okta (its webauthn enrolment).
// - Accepted: the emailed code (enroll_mfa, step 3 of 3), answered for the
//   user as after the password. Okta finishing without asking for the email
//   (a policy without it) completes at the BFF (account_ready).
// - Okta says no (the passkey enrolment again, with or without an error), a
//   malformed credential (never sent) or auth-js throwing on the submit: the
//   passkey step with the failure (2.10), transaction kept so the customer
//   can retry or go on without a passkey.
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
      // Still asked for the passkey (with or without an error): not accepted.
      // settleActivation maps a lockout, and adds fresh options for a retry.
      const mapped = mapActivationTransaction(tx);
      if (mapped.step !== "create_passkey") return settleActivation(client, tx);
      markPasskeyFailed();
      return settleActivation(client, tx);
    }
    // Okta moved past the passkey enrolment without an error: the passkey is
    // saved there. An error reply is not that: no email code is asked for on it.
    if (String(tx.status) === IDX_STATUS.PENDING && !hasIdxError(tx)) {
      activationChoice.passkeySet = true;
      activationChoice.passkeyFailed = false;
    }
    return settleActivation(client, tx, { skipWhenEmailEnrolled: true });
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

// Close the reset at the BFF. The password is already changed at Okta when this runs, so a
// failed call (network, 503) must not turn into the failed screen: retry once, then show
// "password updated" (the next sign-in ends any other session anyway, ADR-0006).
async function finishRecovery(state: string | undefined): Promise<SigninStepResponse> {
  if (!state) return { step: "password_updated" };
  for (let attempt = 0; ; attempt++) {
    try {
      return await postOktaRecoveryFinish(state);
    } catch (e) {
      if (attempt >= 1) {
        devWarn("okta_recovery_finish_failed", { error: e instanceof Error ? e.name : "unknown" });
        return { step: "password_updated" };
      }
    }
  }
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
      const state = tx.meta?.state ?? client.idx.getSavedTransactionMeta()?.state;
      endRecovery(client);
      return finishRecovery(state);
    }
    if (String(tx.status) !== IDX_STATUS.PENDING) {
      endRecovery(client);
      const ended = mapRecoveryTransaction(tx);
      if (ended.step === "failed") logUnhandledStep("recovery_ended", tx);
      return ended;
    }
    const remediation = currentRemediation(tx);
    if (remediation === IDX_REMEDIATION.VERIFICATION_DATA) {
      const data = verificationData(tx);
      const isEmail =
        data?.authenticatorKey === IDX_AUTHENTICATOR.EMAIL &&
        data.methodTypes.includes(IDX_METHOD.EMAIL);
      if (!isEmail || autoSteps >= MAX_AUTO_STEPS) {
        logUnhandledStep("recovery_verification_data", tx);
        return failed();
      }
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
        logUnhandledStep("recovery_select_authenticator", tx);
        return failed();
      }
      tx = await proceed(client, {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
      });
      continue;
    }
    const mapped = mapRecoveryTransaction(tx);
    if (mapped.step === "failed") logUnhandledStep("recovery_step", tx);
    return mapped;
  }
}

export const idxRecoveryStart = (email: string): Promise<SigninStepResponse> =>
  guarded(async () => {
    const start = await postOktaRecoveryStart(email);
    // As in idxIdentify: only the start call may answer 422; a later one is a failure.
    return guarded(() => recoveryAfterStart(email, start));
  }, [429, 422]);

async function recoveryAfterStart(
  email: string,
  start: Awaited<ReturnType<typeof postOktaRecoveryStart>>,
): Promise<SigninStepResponse> {
  if (start.step === "staff") return { step: "staff", redirectTo: start.redirectTo };
  if (start.step === "not_found") return { step: "not_found" };
  if (!start.state) return failed();
  const client = getOktaAuthClient();
  // A transaction saved for an earlier (or another) user must not be reused.
  client.idx.clearTransactionMeta();
  resetActivationChoice();
  let tx = await startIdx(client, { flow: RECOVERY_FLOW, state: start.state });
  // Live run (2026-12-02): the recovery flow opens on `identify` (older orgs: `identify-recovery`).
  const first = currentRemediation(tx);
  if (first === IDX_REMEDIATION.IDENTIFY || first === IDX_REMEDIATION.IDENTIFY_RECOVERY) {
    tx = await proceed(client, { step: first, username: email });
  }
  // An org with passkeys first asks which method to use (Passkeys or Password, no email; live
  // run 2026-12-05). The reset starts from the password challenge, so choose Password.
  if (
    currentRemediation(tx) === IDX_REMEDIATION.SELECT_AUTHENTICATOR &&
    offeredAuthenticatorKeys(tx).includes(IDX_AUTHENTICATOR.PASSWORD)
  ) {
    tx = await proceed(client, {
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      authenticator: IDX_AUTHENTICATOR.PASSWORD,
    });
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
}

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
      const state = tx.meta?.state ?? client.idx.getSavedTransactionMeta()?.state;
      endRecovery(client);
      return finishRecovery(state);
    }
    return settleRecovery(client, tx);
  });
