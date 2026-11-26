/**
 * Pure map from an okta-auth-js IDX transaction (8.x, step mode) to the
 * SigninStepResponse the sign-in screens already understand. No I/O.
 *
 * A transaction that finished with an interaction code is not mapped here:
 * the transport completes it at the BFF. Anything the mapper does not
 * recognise maps to `failed`, so an Okta policy change shows the error
 * screen instead of a stuck one.
 */

import type { SigninError, SigninStepResponse } from "@lasso/api-types";
import type { IdxAuthenticator, IdxMessage, IdxTransaction } from "@okta/okta-auth-js";

// ---------------------------------------------------------------------------
// SPIKE-DEPENDENT VALUES (Task 0 has not run against a real Okta org).
// Remediation names and authenticator keys are taken from the auth-js 8.x
// SDK (remediator classes, AuthenticatorKey). The message i18n keys are best
// guesses at what Okta Identity Engine returns and MUST be confirmed by the
// spike; change them here and nowhere else.
// ---------------------------------------------------------------------------

/** IDX remediation names (auth-js `remediationName` / `nextStep.name`). */
export const IDX_REMEDIATION = {
  IDENTIFY: "identify",
  SELECT_AUTHENTICATOR: "select-authenticator-authenticate",
  CHALLENGE_AUTHENTICATOR: "challenge-authenticator",
  // Seen in the live run (2026-11-26): after the password, Okta first asks to
  // confirm the email method (auth-js AuthenticatorVerificationData, input
  // `methodType`), before select-authenticator-authenticate.
  VERIFICATION_DATA: "authenticator-verification-data",
} as const;

/** `methodType` values for authenticator-verification-data. */
export const IDX_METHOD = {
  EMAIL: "email",
} as const;

/** Authenticator keys (auth-js `AuthenticatorKey`). */
export const IDX_AUTHENTICATOR = {
  PASSWORD: "okta_password",
  EMAIL: "okta_email",
} as const;

/** IDX transaction statuses (auth-js `IdxStatus`). */
export const IDX_STATUS = {
  PENDING: "PENDING",
  SUCCESS: "SUCCESS",
  TERMINAL: "TERMINAL",
} as const;

/** `IdxMessage.class` of an error message. */
export const IDX_ERROR_CLASS = "ERROR";

/** Okta message i18n keys per outcome. UNCONFIRMED: verify in the spike. */
export const IDX_MESSAGE_KEYS = {
  INVALID_PASSWORD: ["incorrectPassword"],
  INVALID_CODE: ["api.authn.error.PASSCODE_INVALID"],
  CODE_EXPIRED: ["api.authn.error.PASSCODE_EXPIRED"],
  LOCKED: ["errors.E0000119"],
} as const satisfies Record<string, readonly string[]>;

// ---------------------------------------------------------------------------

const FAILED: SigninStepResponse = { step: "failed" };

export function mapIdxTransaction(tx: IdxTransaction): SigninStepResponse {
  const errorKeys = errorMessageKeys(tx.messages);
  if (errorKeys.some((key) => includes(IDX_MESSAGE_KEYS.LOCKED, key))) {
    return { step: "locked" };
  }
  if (String(tx.status) !== IDX_STATUS.PENDING) return { ...FAILED };

  switch (currentRemediation(tx)) {
    case IDX_REMEDIATION.IDENTIFY:
      return errorKeys.length ? { ...FAILED } : { step: "email" };
    case IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR:
      return mapChallenge(tx, errorKeys);
    default:
      return { ...FAILED };
  }
}

function mapChallenge(tx: IdxTransaction, errorKeys: string[]): SigninStepResponse {
  const authenticator = currentAuthenticator(tx);
  if (authenticator?.key === IDX_AUTHENTICATOR.PASSWORD) {
    const base: SigninStepResponse = {
      step: "password",
      maskedEmail: maskEmail(identifier(tx)),
      hasPasskey: false,
    };
    return withError(base, errorKeys, [["invalid_password", IDX_MESSAGE_KEYS.INVALID_PASSWORD]]);
  }
  if (authenticator?.key === IDX_AUTHENTICATOR.EMAIL) {
    const profileEmail = authenticator.profile?.email;
    const base: SigninStepResponse = {
      step: "code",
      // Okta already masks the address on the email authenticator profile.
      maskedEmail: typeof profileEmail === "string" ? profileEmail : maskEmail(identifier(tx)),
    };
    return withError(base, errorKeys, [
      ["code_expired", IDX_MESSAGE_KEYS.CODE_EXPIRED],
      ["invalid_code", IDX_MESSAGE_KEYS.INVALID_CODE],
    ]);
  }
  return { ...FAILED };
}

// No error: the step itself. A recognised error: the step plus its inline
// error. An error we do not recognise: failed (never a silent retry loop).
function withError(
  base: SigninStepResponse,
  errorKeys: string[],
  known: [SigninError, readonly string[]][],
): SigninStepResponse {
  if (!errorKeys.length) return base;
  for (const [error, keys] of known) {
    if (errorKeys.some((key) => includes(keys, key))) return { ...base, error };
  }
  return { ...FAILED };
}

/** The remediation the user is on: step mode's nextStep, else the first one Okta offers. */
export function currentRemediation(tx: IdxTransaction): string | undefined {
  return tx.nextStep?.name ?? tx.neededToProceed?.[0]?.name;
}

function currentAuthenticator(tx: IdxTransaction): IdxAuthenticator | undefined {
  return (
    tx.nextStep?.authenticator ??
    tx.nextStep?.relatesTo?.value ??
    tx.neededToProceed?.[0]?.relatesTo?.value ??
    tx.context?.currentAuthenticatorEnrollment?.value ??
    tx.context?.currentAuthenticator?.value
  );
}

/** Authenticator keys offered by a select-authenticator remediation. */
export type VerificationData = { authenticatorKey: string | undefined; methodTypes: string[] };

/**
 * The authenticator-verification-data remediation, when present: which
 * authenticator it is about (its relatesTo, else the current enrollment) and
 * the method types Okta offers in the authenticator form.
 */
export function verificationData(tx: IdxTransaction): VerificationData | undefined {
  const remediation = tx.neededToProceed?.find(
    ({ name }) => name === IDX_REMEDIATION.VERIFICATION_DATA,
  );
  if (!remediation) return undefined;
  const authenticator =
    remediation.relatesTo?.value ?? tx.context?.currentAuthenticatorEnrollment?.value;
  const methodTypes = (remediation.value ?? [])
    .filter((field) => field.name === "authenticator")
    .flatMap((field) => field.form?.value ?? [])
    .filter((input) => input.name === "methodType")
    .flatMap((input) => input.options ?? [])
    .map((option) => option.value)
    .filter((value): value is string => typeof value === "string");
  return { authenticatorKey: authenticator?.key, methodTypes };
}

export function offeredAuthenticatorKeys(tx: IdxTransaction): string[] {
  const remediation = tx.neededToProceed?.find(
    ({ name }) => name === IDX_REMEDIATION.SELECT_AUTHENTICATOR,
  );
  const keys = (remediation?.value ?? [])
    .flatMap((field) => field.options ?? [])
    .map((option) => option.relatesTo?.key)
    .filter((key): key is string => typeof key === "string");
  return [...new Set(keys)];
}

function errorMessageKeys(messages: IdxMessage[] | undefined): string[] {
  return (messages ?? [])
    .filter((message) => message.class === IDX_ERROR_CLASS)
    .map((message) => message.i18n?.key ?? "");
}

function identifier(tx: IdxTransaction): string | undefined {
  const value = tx.context?.user?.value?.identifier;
  return typeof value === "string" ? value : undefined;
}

// Same shape as the BFF's mask_email: j••••••@customerco.com.
function maskEmail(email: string | undefined): string | undefined {
  if (!email) return undefined;
  const at = email.indexOf("@");
  if (at < 1 || at === email.length - 1) return "••••••";
  return `${email[0]}••••••@${email.slice(at + 1)}`;
}

function includes(list: readonly string[], key: string): boolean {
  return list.includes(key);
}
