/**
 * Pure map from an okta-auth-js IDX transaction (8.x, step mode) to the
 * SigninStepResponse the sign-in screens already understand. No I/O.
 *
 * A transaction that finished with an interaction code is not mapped here:
 * the transport completes it at the BFF. Anything the mapper does not
 * recognise maps to `failed`, so an Okta policy change shows the error
 * screen instead of a stuck one.
 */

import {
  PASSWORD_RULES,
  type PasswordRuleId,
  type SigninError,
  type SigninStepResponse,
} from "@lasso/api-types";
import type {
  ActivationData,
  ChallengeData,
  IdxAuthenticator,
  IdxMessage,
  IdxTransaction,
} from "@okta/okta-auth-js";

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
  // Activation (invitation link), from the auth-js 8.x remediators
  // (SelectAuthenticatorEnroll, EnrollAuthenticator). NOT yet seen live: which
  // of these Okta returns after the activation token, and in what order, is
  // spike S8.
  SELECT_AUTHENTICATOR_ENROLL: "select-authenticator-enroll",
  ENROLL_AUTHENTICATOR: "enroll-authenticator",
  // Password path, after the password (auth-js AuthenticatorEnrollmentData,
  // input `methodType`; Skip, input `skip` / step "skip"). NOT yet seen live:
  // whether Okta asks the email enrolment through enrollment data, and
  // whether it offers an optional authenticator with a skip afterwards.
  ENROLLMENT_DATA: "authenticator-enrollment-data",
  SKIP: "skip",
  // Password recovery (auth-js PasswordRecoveryFlow): the address, then the email code, then the
  // new password. NOT yet seen live: see docs/recovery-verification.md.
  IDENTIFY_RECOVERY: "identify-recovery",
  RESET_AUTHENTICATOR: "reset-authenticator",
} as const;

/** `methodType` values for authenticator-verification-data. */
export const IDX_METHOD = {
  EMAIL: "email",
} as const;

/** Authenticator keys (auth-js `AuthenticatorKey`). */
export const IDX_AUTHENTICATOR = {
  PASSWORD: "okta_password",
  EMAIL: "okta_email",
  // Passkey (FIDO2 / WebAuthn). auth-js AuthenticatorKey.WEBAUTHN; NOT yet
  // seen live (no passkey user in the spike org).
  WEBAUTHN: "webauthn",
} as const;

/**
 * WebAuthn credential descriptor type sent to the browser (allowCredentials),
 * as auth-js `webauthn.buildCredentialRequestOptions` builds it.
 */
export const WEBAUTHN_CREDENTIAL_TYPE = "public-key";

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
  // A rejected passkey assertion (Okta answers with the WebAuthn challenge
  // again plus this error). UNCONFIRMED: not in the auth-js SDK; a guess
  // following Okta's `authfactor.<factor>.error.*` key pattern. Any other
  // error on the WebAuthn challenge fails closed.
  PASSKEY_REJECTED: ["authfactor.webauthn.error.invalid_assertion"],
  // A used, expired or invalid activation token. UNCONFIRMED: not in the
  // auth-js SDK; guesses following the Okta sign-in widget's `idx.*` key
  // naming. If Okta answers differently (another key, or an HTTP error that
  // auth-js throws), the link ends on the failed screen instead.
  ACTIVATION_TOKEN_INVALID: ["idx.expired.activation.token", "idx.missing.activation.token"],
  // Okta's password policy rejected the new password (enroll-authenticator for
  // okta_password, message on the passcode field). UNCONFIRMED: not in the
  // auth-js SDK; the Okta sign-in widget's key. Any other error on the
  // password enrolment fails closed.
  PASSWORD_POLICY: ["password.passwordRequirementsNotMet"],
  // The new password was used before. CONFIRMED live (2026-12-03), both HTTP 401
  // on /idp/idx/challenge/answer: password.current ("Password cannot be your
  // current password") and password.inHistory ("Password has been used too
  // recently", an older password within the policy's history).
  PASSWORD_REUSED: ["password.current", "password.inHistory"],
  // Too many wrong codes. CONFIRMED live (2026-12-03): the sixth wrong code in one reset got
  // HTTP 429 with this key. Okta's limit is about 5 tries, and it does not say so in its answers.
  TOO_MANY_REQUESTS: ["oie.tooManyRequests"],
  // The Okta session behind the sign-in or reset ran out (a few minutes). CONFIRMED live
  // (2026-12-03): HTTP 401, "The session has expired.", no remediation.
  SESSION_EXPIRED: ["idx.session.expired"],
  // A rejected NEW passkey (enroll-authenticator for webauthn answered again
  // with an error) deliberately has no key list: the keys are not in the
  // auth-js SDK and no passkey has been enrolled live yet (Okta's RP ID is its
  // own domain, so localhost cannot create one). ANY error there is treated as
  // a rejection (see passkeyRejected); record the real keys in the live run.
} as const satisfies Record<string, readonly string[]>;

/**
 * Okta message keys naming one failed password rule -> the rule id the screen
 * marks as not met (PASSWORD_RULES in @lasso/api-types). UNCONFIRMED guesses
 * following the Okta sign-in widget's `password.complexity.*` naming; Okta may
 * only send PASSWORD_POLICY (then no rule is marked, the screen's own check
 * still shows which rules are met). Each also counts as a policy rejection.
 */
export const IDX_PASSWORD_RULE_KEYS: Readonly<Record<string, PasswordRuleId>> = {
  "password.complexity.length": "min_length",
  "password.complexity.uppercase": "uppercase",
  "password.complexity.number": "number",
  "password.complexity.symbol": "special",
};

/**
 * A rejected activation token at Okta's /interact. Live run (2026-11-26): a
 * made-up token makes /interact answer HTTP 400 and auth-js `idx.start`
 * throws. auth-js 8.0.1 (http/request.js formatError) throws an `OAuthError`
 * (body with `error` + `error_description`, HTTP answer on `resp`) or else an
 * `AuthApiError` (HTTP answer on `xhr`). UNCONFIRMED: the real 400 body, and
 * whether an expired, an already-used and an unknown token all answer 400.
 * Only the error name and the status are relied on, not the error code.
 */
export const IDX_INTERACT_REJECTION = {
  ERROR_NAMES: ["OAuthError", "AuthApiError"],
  STATUS: 400,
} as const;

// ---------------------------------------------------------------------------

const FAILED: SigninStepResponse = { step: "failed" };

/**
 * True when `err` (or an error it wraps through `cause`) is auth-js's error
 * for an HTTP 400 answer from Okta. Only meaningful around `idx.start` with an
 * activation token, whose first request is /interact. A fetch exception
 * (network, CORS) has no HTTP answer, so it is never a rejection.
 */
export function isActivationTokenRejection(err: unknown): boolean {
  for (let current = err, depth = 0; depth < 4; depth++) {
    if (typeof current !== "object" || current === null) return false;
    const candidate = current as {
      name?: unknown;
      resp?: { status?: unknown } | null;
      xhr?: { status?: unknown } | null;
      cause?: unknown;
    };
    const status = candidate.resp?.status ?? candidate.xhr?.status;
    if (
      typeof candidate.name === "string" &&
      includes(IDX_INTERACT_REJECTION.ERROR_NAMES, candidate.name) &&
      status === IDX_INTERACT_REJECTION.STATUS
    ) {
      return true;
    }
    current = candidate.cause;
  }
  return false;
}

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
    case IDX_REMEDIATION.SELECT_AUTHENTICATOR:
      // The transport answers every other choice itself; only the
      // passkey-first choice is a screen (the passkey one).
      return passkeyFirst(tx) && !errorKeys.length ? passkeyStep(tx) : { ...FAILED };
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
      hasPasskey: offeredAuthenticatorKeys(tx).includes(IDX_AUTHENTICATOR.WEBAUTHN),
    };
    // Okta asking for the password again with an error means it rejected the
    // password, whatever key it uses (`incorrectPassword` is not in the auth-js
    // SDK, and orgs differ). A locked account was answered above.
    return errorKeys.length ? { ...base, error: "invalid_password" } : base;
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
  if (authenticator?.key === IDX_AUTHENTICATOR.WEBAUTHN) {
    return withError(passkeyStep(tx), errorKeys, [
      ["passkey_failed", IDX_MESSAGE_KEYS.PASSKEY_REJECTED],
    ]);
  }
  return { ...FAILED };
}

/** The passkey screen for this transaction (no error, no options). */
export function passkeyStep(tx: IdxTransaction): SigninStepResponse {
  return { step: "passkey", maskedEmail: maskEmail(identifier(tx)), hasPasskey: true };
}

/**
 * Okta asks to choose the first factor and the passkey is one of the choices:
 * offered with the password, or on its own. After the password (password no
 * longer offered) a passkey offered next to the email code is the second
 * factor, which this does not cover.
 */
export function passkeyFirst(tx: IdxTransaction): boolean {
  const offered = offeredAuthenticatorKeys(tx);
  if (!offered.includes(IDX_AUTHENTICATOR.WEBAUTHN)) return false;
  return offered.includes(IDX_AUTHENTICATOR.PASSWORD) || offered.length === 1;
}

/** The key of the authenticator the user is being challenged for, if any. */
export function challengedAuthenticatorKey(tx: IdxTransaction): string | undefined {
  if (currentRemediation(tx) !== IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR) return undefined;
  return currentAuthenticator(tx)?.key;
}

/**
 * Browser request options for the WebAuthn challenge, in the JSON shape
 * `getPasskey` (src/lib/webauthn.ts) takes: the same fields auth-js
 * `webauthn.buildCredentialRequestOptions(challengeData, enrollments)` sets
 * (challenge, userVerification, allowCredentials from the enrolled WebAuthn
 * credential ids, rpId when Okta sends one), left as the base64url strings
 * Okta sends instead of decoded to buffers. Undefined when this is not a
 * WebAuthn challenge or Okta sent no challenge.
 */
export function passkeyRequestOptions(tx: IdxTransaction): Record<string, unknown> | undefined {
  if (challengedAuthenticatorKey(tx) !== IDX_AUTHENTICATOR.WEBAUTHN) return undefined;
  const challengeData: Partial<ChallengeData> | undefined =
    currentAuthenticator(tx)?.contextualData?.challengeData;
  if (typeof challengeData?.challenge !== "string" || !challengeData.challenge) return undefined;
  const enrollments =
    tx.nextStep?.authenticatorEnrollments ?? tx.context?.authenticatorEnrollments?.value ?? [];
  const allowCredentials = enrollments
    .filter((enrollment) => enrollment.key === IDX_AUTHENTICATOR.WEBAUTHN)
    .map((enrollment) => enrollment.credentialId)
    .filter((id): id is string => typeof id === "string" && id.length > 0)
    .map((id) => ({ type: WEBAUTHN_CREDENTIAL_TYPE, id }));
  return {
    challenge: challengeData.challenge,
    ...(challengeData.rpId && { rpId: challengeData.rpId }),
    ...(challengeData.userVerification && { userVerification: challengeData.userVerification }),
    allowCredentials,
  };
}

// ---------------------------------------------------------------------------
// Activation (invitation link -> set up a sign-in method)
// ---------------------------------------------------------------------------

/**
 * The activation screens' step for a transaction started with an activation
 * token. Pure, like mapIdxTransaction; the transport answers the email-only
 * enrolment choice itself and adds the passkey options.
 *
 * - token rejected (message key) or Okta asks who the user is -> invitation_expired
 * - lockout key -> verification_locked
 * - choose a method to enrol, password or passkey offered -> choose_method
 * - email code to enrol or to answer -> verify_email (with its inline errors)
 * - enrolling the password / the passkey -> create_password / create_passkey
 *   (Okta's password policy rejection -> create_password, password_policy;
 *   Okta rejecting the new passkey -> choose_method, passkey_failed)
 * - Okta asks to sign in with an existing password or passkey -> existing_account
 * - anything else -> failed
 *
 * Once the sign-in method is set (`passwordSet`): the emailed code is the
 * second step -> enroll_mfa (with its inline errors); a lockout ->
 * verification_locked (the expired-invitation page); anything else -> failed.
 */
export type ActivationPhase = {
  /**
   * The sign-in method is set (the password, or the passkey, saved in Okta):
   * the email code is the second step (enroll_mfa), and nothing but that code
   * step is expected any more. Named for the password path, which came first.
   */
  passwordSet?: boolean;
};

export function mapActivationTransaction(
  tx: IdxTransaction,
  { passwordSet = false }: ActivationPhase = {},
): SigninStepResponse {
  const errorKeys = errorMessageKeys(tx.messages);
  if (errorKeys.some((key) => includes(IDX_MESSAGE_KEYS.ACTIVATION_TOKEN_INVALID, key))) {
    return { step: "invitation_expired" };
  }
  if (errorKeys.some((key) => includes(IDX_MESSAGE_KEYS.LOCKED, key))) {
    // Too many wrong codes disable the invitation, whichever code it was (the first, or the
    // second step after the method): the customer asks for a new one on the expired page.
    return { step: "verification_locked" };
  }
  if (String(tx.status) !== IDX_STATUS.PENDING) return { ...FAILED };
  if (passwordSet) return secondStep(tx, errorKeys);

  const key = currentAuthenticator(tx)?.key;
  switch (currentRemediation(tx)) {
    case IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL:
      return !errorKeys.length && activationChoiceOffered(tx)
        ? { step: "choose_method" }
        : { ...FAILED };
    case IDX_REMEDIATION.ENROLL_AUTHENTICATOR:
      if (key === IDX_AUTHENTICATOR.EMAIL) return verifyEmailStep(tx, errorKeys);
      if (key === IDX_AUTHENTICATOR.PASSWORD && errorKeys.length) {
        return passwordRejected(tx);
      }
      if (key === IDX_AUTHENTICATOR.WEBAUTHN && errorKeys.length) return passkeyRejected(tx);
      if (errorKeys.length) return { ...FAILED };
      if (key === IDX_AUTHENTICATOR.PASSWORD) return { step: "create_password" };
      if (key === IDX_AUTHENTICATOR.WEBAUTHN) return { step: "create_passkey" };
      return { ...FAILED };
    case IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR:
      if (key === IDX_AUTHENTICATOR.EMAIL) return verifyEmailStep(tx, errorKeys);
      if (errorKeys.length) return { ...FAILED };
      return key === IDX_AUTHENTICATOR.PASSWORD || key === IDX_AUTHENTICATOR.WEBAUTHN
        ? existingAccount(tx)
        : { ...FAILED };
    case IDX_REMEDIATION.SELECT_AUTHENTICATOR:
      return errorKeys.length ? { ...FAILED } : existingAccount(tx);
    case IDX_REMEDIATION.IDENTIFY:
      return errorKeys.length ? { ...FAILED } : { step: "invitation_expired" };
    default:
      return { ...FAILED };
  }
}

// The one emailed code (2.9). Okta normally asks for it after the sign-in method; a policy that
// asks for the email first shows the same code screen, before the method choice.
function verifyEmailStep(tx: IdxTransaction, errorKeys: string[]): SigninStepResponse {
  const profileEmail = currentAuthenticator(tx)?.profile?.email;
  const base: SigninStepResponse = {
    step: "enroll_mfa",
    maskedEmail: typeof profileEmail === "string" ? profileEmail : maskEmail(identifier(tx)),
  };
  return withError(base, errorKeys, [
    ["code_expired", IDX_MESSAGE_KEYS.CODE_EXPIRED],
    ["invalid_code", IDX_MESSAGE_KEYS.INVALID_CODE],
  ]);
}

// After the password: only the emailed code (to enrol or to answer the
// email) is a screen. The transport answers the email choice itself.
function secondStep(tx: IdxTransaction, errorKeys: string[]): SigninStepResponse {
  if (!emailCodeRemediation(tx)) return { ...FAILED };
  const profileEmail = currentAuthenticator(tx)?.profile?.email;
  const base: SigninStepResponse = {
    step: "enroll_mfa",
    maskedEmail: typeof profileEmail === "string" ? profileEmail : maskEmail(identifier(tx)),
  };
  return withError(base, errorKeys, [
    ["code_expired", IDX_MESSAGE_KEYS.CODE_EXPIRED],
    ["invalid_code", IDX_MESSAGE_KEYS.INVALID_CODE],
  ]);
}

// Okta's password policy said no: stay on the password screen with the rules
// Okta named (in the screen's order), none when it named none. An error key we
// do not know (alone or next to a known one): stay on the screen and show
// Okta's own text for it; only when Okta sent no text is it failed.
function passwordRejected(
  tx: IdxTransaction,
  step: "create_password" | "set_new_password" = "create_password",
): SigninStepResponse {
  const errorKeys = errorMessageKeys(tx.messages);
  // "Used too recently" is the message the user needs, so it wins over any
  // other error Okta sends next to it.
  if (errorKeys.some((key) => includes(IDX_MESSAGE_KEYS.PASSWORD_REUSED, key))) {
    return { step, error: "password_reused" };
  }
  const isRuleKey = (key: string) => Object.hasOwn(IDX_PASSWORD_RULE_KEYS, key);
  const isPolicy = (key: string) =>
    includes(IDX_MESSAGE_KEYS.PASSWORD_POLICY, key) || isRuleKey(key);
  const isKnown = (key: string) => isPolicy(key) || includes(IDX_MESSAGE_KEYS.PASSWORD_REUSED, key);
  if (!errorKeys.every(isPolicy)) {
    // Okta's text for the first error we do not know. Shown as plain text.
    const unknownText = errorTexts(tx.messages, (key) => !isKnown(key))[0];
    return unknownText
      ? { step, error: "password_rejected", errorMessage: unknownText }
      : { ...FAILED };
  }
  const named = new Set(errorKeys.filter(isRuleKey).map((key) => IDX_PASSWORD_RULE_KEYS[key]));
  return {
    step,
    error: "password_policy",
    failedRules: PASSWORD_RULES.map((rule) => rule.id).filter((id) => named.has(id)),
  };
}

/**
 * Okta did not accept the new passkey: it answers with the passkey enrolment
 * again plus an error. The rejection keys are unknown (see the note in
 * IDX_MESSAGE_KEYS), so any error on the passkey enrolment
 * counts (a lockout was already mapped). Back to the method choice with the
 * passkey marked unavailable, so the password still works; no method list to
 * go back to: failed.
 */
export function passkeyRejected(tx: IdxTransaction): SigninStepResponse {
  return activationChoiceOffered(tx)
    ? { step: "choose_method", error: "passkey_failed" }
    : { ...FAILED };
}

/**
 * Okta is on a step that can follow the password enrolment (choose an
 * authenticator to enrol, or enrol the email) and already lists the password
 * as enrolled: the second step, also after a reload. Sign-in steps
 * (select-authenticator-authenticate, challenge-authenticator) never are: an
 * already-active user opening the link must reach existing_account.
 */
export function enrolmentAfterPassword(tx: IdxTransaction): boolean {
  if (!passwordEnrolled(tx)) return false;
  const remediation = currentRemediation(tx);
  if (remediation === IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL) return true;
  return (
    (remediation === IDX_REMEDIATION.ENROLL_AUTHENTICATOR ||
      remediation === IDX_REMEDIATION.ENROLLMENT_DATA) &&
    currentAuthenticator(tx)?.key === IDX_AUTHENTICATOR.EMAIL
  );
}

/** Okta lists the email among the user's enrolled authenticators. */
export function emailEnrolled(tx: IdxTransaction): boolean {
  return (tx.context?.authenticatorEnrollments?.value ?? []).some(
    (enrollment) => enrollment.key === IDX_AUTHENTICATOR.EMAIL,
  );
}

/** Okta lists the password among the user's enrolled authenticators. */
export function passwordEnrolled(tx: IdxTransaction): boolean {
  return (tx.context?.authenticatorEnrollments?.value ?? []).some(
    (enrollment) => enrollment.key === IDX_AUTHENTICATOR.PASSWORD,
  );
}

function existingAccount(tx: IdxTransaction): SigninStepResponse {
  const maskedEmail = maskEmail(identifier(tx));
  return { step: "existing_account", ...(maskedEmail && { maskedEmail }) };
}

/** Okta offers the password or the passkey to enrol: the user's method choice. */
export function activationChoiceOffered(tx: IdxTransaction): boolean {
  const offered = offeredAuthenticatorKeys(tx, IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL);
  return (
    offered.includes(IDX_AUTHENTICATOR.PASSWORD) || offered.includes(IDX_AUTHENTICATOR.WEBAUTHN)
  );
}

/** The key of the authenticator being enrolled, if Okta is on enroll-authenticator. */
export function enrollingAuthenticatorKey(tx: IdxTransaction): string | undefined {
  if (currentRemediation(tx) !== IDX_REMEDIATION.ENROLL_AUTHENTICATOR) return undefined;
  return currentAuthenticator(tx)?.key;
}

/** The remediation to send an email code to (enrol or challenge), if Okta asks for one. */
export function emailCodeRemediation(tx: IdxTransaction): string | undefined {
  const remediation = currentRemediation(tx);
  const isCodeStep =
    remediation === IDX_REMEDIATION.ENROLL_AUTHENTICATOR ||
    remediation === IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR;
  return isCodeStep && currentAuthenticator(tx)?.key === IDX_AUTHENTICATOR.EMAIL
    ? remediation
    : undefined;
}

/**
 * What auth-js `webauthn.buildCredentialCreationOptions(activationData,
 * enrollments)` needs, when Okta is enrolling a passkey and sent its
 * activation data (`contextualData.activationData`). Undefined otherwise.
 */
export function passkeyActivationData(
  tx: IdxTransaction,
): { activationData: ActivationData; enrollments: IdxAuthenticator[] } | undefined {
  if (enrollingAuthenticatorKey(tx) !== IDX_AUTHENTICATOR.WEBAUTHN) return undefined;
  const activationData: Partial<ActivationData> | undefined =
    currentAuthenticator(tx)?.contextualData?.activationData;
  if (
    typeof activationData?.challenge !== "string" ||
    !activationData.challenge ||
    typeof activationData.user?.id !== "string" ||
    !activationData.rp
  ) {
    return undefined;
  }
  const enrollments =
    tx.nextStep?.authenticatorEnrollments ?? tx.context?.authenticatorEnrollments?.value ?? [];
  return { activationData: activationData as ActivationData, enrollments };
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

export type VerificationData = { authenticatorKey: string | undefined; methodTypes: string[] };

/**
 * The authenticator-verification-data remediation (or the named one, e.g.
 * authenticator-enrollment-data), when present: which
 * authenticator it is about (its relatesTo, else the current enrollment) and
 * the method types Okta offers in the authenticator form.
 */
export function verificationData(
  tx: IdxTransaction,
  remediationName: string = IDX_REMEDIATION.VERIFICATION_DATA,
): VerificationData | undefined {
  const remediation = tx.neededToProceed?.find(({ name }) => name === remediationName);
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

/**
 * Authenticator keys offered by a select-authenticator remediation: the
 * sign-in one by default, or `select-authenticator-enroll` when named.
 */
export function offeredAuthenticatorKeys(
  tx: IdxTransaction,
  remediationName: string = IDX_REMEDIATION.SELECT_AUTHENTICATOR,
): string[] {
  const remediation = tx.neededToProceed?.find(({ name }) => name === remediationName);
  const keys = (remediation?.value ?? [])
    .flatMap((field) => field.options ?? [])
    .map((option) => option.relatesTo?.key)
    .filter((key): key is string => typeof key === "string");
  return [...new Set(keys)];
}

/** Okta's reply carries at least one error message. */
export function hasIdxError(tx: IdxTransaction): boolean {
  return errorMessageKeys(tx.messages).length > 0;
}

/** The Okta session ran out (live run, 2026-12-03: HTTP 401, idx.session.expired). */
export function isSessionExpired(tx: IdxTransaction): boolean {
  return errorMessageKeys(tx.messages).some((key) =>
    includes(IDX_MESSAGE_KEYS.SESSION_EXPIRED, key),
  );
}

/** Okta refused for too many attempts (live run, 2026-12-03: HTTP 429, oie.tooManyRequests). */
export function isTooManyRequests(tx: IdxTransaction): boolean {
  return errorMessageKeys(tx.messages).some((key) =>
    includes(IDX_MESSAGE_KEYS.TOO_MANY_REQUESTS, key),
  );
}

// Longest Okta text we show on a screen.
const MAX_ERROR_TEXT = 200;

/** Okta's readable text for the error messages whose key passes `pick`; blank ones skipped. */
function errorTexts(messages: IdxMessage[] | undefined, pick: (key: string) => boolean): string[] {
  return (messages ?? [])
    .filter((message) => message.class === IDX_ERROR_CLASS && pick(message.i18n?.key ?? ""))
    .map((message) => (typeof message.message === "string" ? message.message.trim() : ""))
    .filter((text) => text.length > 0)
    .map((text) => text.slice(0, MAX_ERROR_TEXT));
}

function errorMessageKeys(messages: IdxMessage[] | undefined): string[] {
  return (messages ?? [])
    .filter((message) => message.class === IDX_ERROR_CLASS)
    .map((message) => message.i18n?.key ?? "");
}

/**
 * The full email of the invited person, when Okta names it (the user context's identifier).
 * Shown on the invitation's Log In step; undefined when Okta does not say.
 */
export function activationEmail(tx: IdxTransaction): string | undefined {
  return identifier(tx);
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

/**
 * The screen for a password-recovery transaction: the emailed code (3.7), the new password (3.8),
 * or the expired screen (3.9). Anything else, or an error this does not know, fails closed.
 */
export function mapRecoveryTransaction(tx: IdxTransaction): SigninStepResponse {
  const errorKeys = errorMessageKeys(tx.messages);
  if (String(tx.status) !== IDX_STATUS.PENDING) {
    // Ended: an expired code or attempt (or a lockout, which has its own screen at sign-in).
    return errorKeys.some((key) => includes(IDX_MESSAGE_KEYS.CODE_EXPIRED, key))
      ? { step: "reset_expired" }
      : { ...FAILED };
  }
  switch (currentRemediation(tx)) {
    case IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR: {
      if (currentAuthenticator(tx)?.key !== IDX_AUTHENTICATOR.EMAIL) return { ...FAILED };
      const profileEmail = currentAuthenticator(tx)?.profile?.email;
      const base: SigninStepResponse = {
        step: "reset_sent",
        maskedEmail: typeof profileEmail === "string" ? profileEmail : maskEmail(identifier(tx)),
      };
      return withError(base, errorKeys, [
        ["code_expired", IDX_MESSAGE_KEYS.CODE_EXPIRED],
        ["invalid_code", IDX_MESSAGE_KEYS.INVALID_CODE],
      ]);
    }
    case IDX_REMEDIATION.RESET_AUTHENTICATOR:
      return errorKeys.length
        ? passwordRejected(tx, "set_new_password")
        : { step: "set_new_password" };
    default:
      return { ...FAILED };
  }
}
