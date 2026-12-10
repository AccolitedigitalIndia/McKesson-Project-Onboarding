import { AuthApiError, OAuthError, type IdxTransaction } from "@okta/okta-auth-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../onboardingApi";
import {
  IDX_AUTHENTICATOR,
  IDX_MESSAGE_KEYS,
  IDX_METHOD,
  IDX_PASSWORD_RULE_KEYS,
  IDX_REMEDIATION,
} from "../idxStepMapper";

// auth-js is replaced by a fake client; fetch is stubbed. Nothing reaches Okta
// or the BFF.
const client = vi.hoisted(() => ({
  idx: {
    start: vi.fn(),
    proceed: vi.fn(),
    cancel: vi.fn(),
    canProceed: vi.fn(),
    clearTransactionMeta: vi.fn(),
    getSavedTransactionMeta: vi.fn(),
    setFlow: vi.fn(),
  },
  token: { exchangeCodeForTokens: vi.fn(), getWithoutPrompt: vi.fn() },
  tokenManager: { setTokens: vi.fn(), add: vi.fn() },
}));
const getOktaAuthClient = vi.hoisted(() => vi.fn(() => client));
vi.mock("../../../lib/signin/oktaAuthClient", () => ({ getOktaAuthClient }));

import {
  idxActivationEmail,
  idxActivationMfa,
  idxActivationMfaResend,
  idxActivationPasskey,
  idxActivationPasskeyOptions,
  idxActivationPassword,
  idxActivationSkipPasskey,
  idxActivationStart,
  idxCancel,
  idxCode,
  idxIdentify,
  idxPasskeyOptions,
  idxPasskeySignin,
  idxPassword,
  idxResendCode,
  idxState,
  idxSwitchMethod,
} from "../oktaIdxTransport";

const EMAIL_ADDRESS = "amit.patel@patelophthalmology.com";
const STATE = "attempt-state-1";
const CODE_VERIFIER = "v".repeat(43);
const INTERACTION_CODE = "interaction-code-1";

function pending(name: string, authenticatorKey?: string, extra: object = {}): IdxTransaction {
  return {
    status: "PENDING",
    nextStep: { name, ...(authenticatorKey && { authenticator: { key: authenticatorKey } }) },
    neededToProceed: [{ name }],
    context: { user: { type: "object", value: { identifier: EMAIL_ADDRESS } } },
    actions: {},
    ...extra,
  } as unknown as IdxTransaction;
}

const identifyTx = () => pending(IDX_REMEDIATION.IDENTIFY);
const passwordTx = () =>
  pending(IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, IDX_AUTHENTICATOR.PASSWORD);
const codeTx = () => pending(IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, IDX_AUTHENTICATOR.EMAIL);
const selectEmailTx = () =>
  pending(IDX_REMEDIATION.SELECT_AUTHENTICATOR, undefined, {
    neededToProceed: [
      {
        name: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        value: [
          {
            name: "authenticator",
            options: [{ label: "Email", value: {}, relatesTo: { key: IDX_AUTHENTICATOR.EMAIL } }],
          },
        ],
      },
    ],
  });
// After the password Okta asks to confirm the email method first, then offers
// select-authenticator (live run shape; synthetic values). No nextStep: the
// transaction is read straight from the remediations.
const verificationDataTx = (key: string = IDX_AUTHENTICATOR.EMAIL, method = "email") => {
  const enrollment = {
    id: "eae-synthetic-1",
    key,
    type: key === IDX_AUTHENTICATOR.EMAIL ? "email" : "phone",
    profile: { email: "a***l@example.com" },
  };
  const relatesTo = { type: "object", value: enrollment };
  return {
    status: "PENDING",
    neededToProceed: [
      {
        name: IDX_REMEDIATION.VERIFICATION_DATA,
        relatesTo,
        value: [
          {
            name: "authenticator",
            label: "Email",
            form: {
              value: [
                { name: "id", required: true, mutable: false, value: enrollment.id },
                {
                  name: "methodType",
                  type: "string",
                  required: true,
                  options: [{ label: "Email", value: method }],
                },
              ],
            },
          },
          { name: "stateHandle", visible: false, value: "synthetic-state-handle" },
        ],
      },
      {
        name: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        value: [{ name: "authenticator", options: [{ label: "Email", value: {}, relatesTo }] }],
      },
    ],
    context: {
      currentAuthenticatorEnrollment: relatesTo,
      user: { type: "object", value: { identifier: "amit.patel@example.com" } },
    },
    actions: {},
  } as unknown as IdxTransaction;
};
const successTx = () =>
  ({
    status: "SUCCESS",
    interactionCode: INTERACTION_CODE,
    meta: { state: STATE, codeVerifier: CODE_VERIFIER, interactionHandle: "ih" },
    neededToProceed: [],
    actions: {},
  }) as unknown as IdxTransaction;

const fetchMock = vi.fn();

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

function calls(path: string): [string, RequestInit][] {
  return (fetchMock.mock.calls as [string, RequestInit][]).filter(([url]) => url === path);
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  client.idx.canProceed.mockReturnValue(true);
});

afterEach(() => {
  vi.clearAllMocks();
  // Drop persistent or unused queued proceed results so they cannot leak.
  client.idx.proceed.mockReset();
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  localStorage.clear();
});

describe("oktaIdxTransport", () => {
  it("staff_email_returns_staff_without_calling_auth_js", async () => {
    fetchMock.mockResolvedValueOnce(
      json({ step: "staff", redirectTo: "https://staff.example.com/login?login_hint=x" }),
    );

    const result = await idxIdentify("someone@mckesson.com");

    expect(result).toEqual({
      step: "staff",
      redirectTo: "https://staff.example.com/login?login_hint=x",
    });
    const [[url, init]] = calls("/auth/signin/okta/start");
    expect(url).toBe("/auth/signin/okta/start");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(JSON.parse(String(init.body))).toEqual({ email: "someone@mckesson.com" });
    expect(getOktaAuthClient).not.toHaveBeenCalled();
    expect(client.idx.start).not.toHaveBeenCalled();
  });

  it("unknown_email_returns_not_found_without_calling_auth_js", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "not_found" }));

    const result = await idxIdentify("nobody@clinic.example");

    expect(result).toEqual({ step: "not_found" });
    expect(getOktaAuthClient).not.toHaveBeenCalled();
    expect(client.idx.start).not.toHaveBeenCalled();
  });

  // A reserved domain (.invalid, .test) passes the page's own check but the backend answers 422:
  // the email screen shows "Enter a valid email address.", not the failure page.
  it.each(["qa-not-a-user@example.invalid", "someone@clinic.test"])(
    "a_422_on_start_for_%s_is_an_api_422_not_failed",
    async (email) => {
      fetchMock.mockResolvedValueOnce(json({ detail: "validation error" }, 422));

      await expect(idxIdentify(email)).rejects.toMatchObject({ name: "ApiError", status: 422 });

      expect(getOktaAuthClient).not.toHaveBeenCalled();
    },
  );

  // Only the start call may answer 422 "the email is refused": a 422 from anything after it is a
  // failure of its own, not an invalid address.
  it("a_422_after_the_start_is_failed_not_an_invalid_email", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockRejectedValueOnce(new ApiError(422));

    expect(await idxIdentify(EMAIL_ADDRESS)).toEqual(expect.objectContaining({ step: "failed" }));
  });

  it("a_429_after_the_start_is_still_too_many_attempts", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockRejectedValueOnce(new ApiError(429));

    await expect(idxIdentify(EMAIL_ADDRESS)).rejects.toMatchObject({ status: 429 });
  });

  // An account whose sign-in methods were reset (a reactivation) is asked to set one up while
  // signing in: the activation screens take over, and cancelling from there is the usual cancel.
  it("a_sign_in_that_lands_on_an_enrolment_goes_to_the_password_set_up_and_can_be_cancelled", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed.mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.PASSWORD]));
    client.idx.proceed.mockResolvedValue(
      enrollingTx({ key: IDX_AUTHENTICATOR.PASSWORD }, [], [IDX_AUTHENTICATOR.PASSWORD]),
    );

    const result = await idxIdentify(EMAIL_ADDRESS);

    expect(result.step).not.toBe("failed");
    expect(result.step).toBe("create_password");

    client.idx.cancel.mockResolvedValueOnce(undefined);
    fetchMock.mockResolvedValue(json({}));
    await expect(idxCancel()).resolves.toBeUndefined();
    expect(client.idx.cancel).toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("a_500_on_start_is_still_failed", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "boom" }, 500));

    expect(await idxIdentify("a@clinic.example")).toEqual(
      expect.objectContaining({ step: "failed" }),
    );
  });

  it("clears_saved_transaction_before_identify", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed.mockResolvedValueOnce(passwordTx());

    await idxIdentify(EMAIL_ADDRESS);

    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta.mock.invocationCallOrder[0]).toBeLessThan(
      client.idx.start.mock.invocationCallOrder[0] ?? 0,
    );
  });

  it("password_then_code_completes_with_bff_and_returns_done", async () => {
    fetchMock
      .mockResolvedValueOnce(json({ step: "idx", state: STATE }))
      .mockResolvedValueOnce(json({ step: "done", redirectTo: "/onboarding" }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed
      .mockResolvedValueOnce(passwordTx()) // identify
      .mockResolvedValueOnce(selectEmailTx()) // password accepted, Okta asks which factor
      .mockResolvedValueOnce(codeTx()) // email selected, code sent
      .mockResolvedValueOnce(successTx()); // code accepted

    await expect(idxIdentify(EMAIL_ADDRESS)).resolves.toMatchObject({ step: "password" });
    // max_age "0": a live Okta session (left by any earlier Okta sign-in) must not skip the factors.
    expect(client.idx.start).toHaveBeenCalledWith(
      expect.objectContaining({ state: STATE, maxAge: "0" }),
    );
    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ step: IDX_REMEDIATION.IDENTIFY, username: EMAIL_ADDRESS }),
    );

    await expect(idxPassword("correct horse")).resolves.toMatchObject({ step: "code" });
    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        password: "correct horse",
      }),
    );
    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      3,
      expect.objectContaining({
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
      }),
    );

    await expect(idxCode("123456")).resolves.toEqual({ step: "done", redirectTo: "/onboarding" });
    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      4,
      expect.objectContaining({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        verificationCode: "123456",
      }),
    );
    expect(calls("/auth/signin/okta/complete")).toHaveLength(1);
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("completion_sends_interaction_code_and_verifier_never_tokens", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "done", redirectTo: "/" }));
    client.idx.proceed.mockResolvedValueOnce(successTx());

    await expect(idxCode("123456")).resolves.toEqual({ step: "done", redirectTo: "/" });

    // Every IDX call asks auth-js not to redeem the interaction code itself.
    for (const [options] of client.idx.proceed.mock.calls as [Record<string, unknown>][]) {
      expect(options.exchangeCodeForTokens).toBe(false);
    }
    const [[, init]] = calls("/auth/signin/okta/complete");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(JSON.parse(String(init.body))).toEqual({
      state: STATE,
      interactionCode: INTERACTION_CODE,
      codeVerifier: CODE_VERIFIER,
    });
    expect(client.token.exchangeCodeForTokens).not.toHaveBeenCalled();
    expect(client.token.getWithoutPrompt).not.toHaveBeenCalled();
    expect(client.tokenManager.setTokens).not.toHaveBeenCalled();
    expect(client.tokenManager.add).not.toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("network_error_maps_to_failed", async () => {
    // BFF unreachable on start.
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(idxIdentify(EMAIL_ADDRESS)).resolves.toEqual({ step: "failed" });

    // Okta unreachable or CORS-blocked (auth-js rejects).
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(idxIdentify(EMAIL_ADDRESS)).resolves.toEqual({ step: "failed" });

    client.idx.proceed.mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxPassword("pw")).resolves.toEqual({ step: "failed" });
    client.idx.proceed.mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxResendCode()).resolves.toEqual({ step: "failed" });

    // auth-js not configured (missing issuer or client id).
    getOktaAuthClient.mockImplementationOnce(() => {
      throw new Error("not configured");
    });
    await expect(idxState()).resolves.toEqual({ step: "failed" });

    // BFF rejects the completion: failed, and the spent transaction is dropped.
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockResolvedValueOnce(json({ detail: "boom" }, 500));
    await expect(idxCode("123456")).resolves.toEqual({ step: "failed" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("resumes_code_step_after_reload", async () => {
    client.idx.canProceed.mockReturnValue(true);
    // With autoRemediate: false auth-js skips remediation, so the resumed
    // transaction has NO nextStep: only the raw remediations (relatesTo
    // resolved by idx-js) and the context.
    const resumedTx = {
      status: "PENDING",
      neededToProceed: [
        {
          name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
          relatesTo: {
            type: "object",
            value: {
              key: IDX_AUTHENTICATOR.EMAIL,
              profile: { email: "a***l@patelophthalmology.com" },
            },
          },
        },
      ],
      context: { user: { type: "object", value: { identifier: EMAIL_ADDRESS } } },
      actions: {},
    } as unknown as IdxTransaction;
    client.idx.proceed.mockResolvedValueOnce(resumedTx);

    await expect(idxState()).resolves.toEqual({
      step: "code",
      maskedEmail: "a••••••@patelophthalmology.com",
    });
    // Resume reads the saved transaction; it must not remediate (no new email).
    expect(client.idx.proceed).toHaveBeenCalledWith(
      expect.objectContaining({ autoRemediate: false }),
    );
    expect(fetchMock).not.toHaveBeenCalled();

    // Nothing saved: start again at the email screen.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxState()).resolves.toEqual({ step: "email" });
  });

  it("verification_data_step_is_submitted_with_email_method_then_code_step", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(verificationDataTx()) // password accepted
      .mockResolvedValueOnce(codeTx()); // email method confirmed, code sent

    await expect(idxPassword("correct horse")).resolves.toMatchObject({ step: "code" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(2);
    expect(client.idx.proceed).toHaveBeenNthCalledWith(2, {
      step: IDX_REMEDIATION.VERIFICATION_DATA,
      methodType: IDX_METHOD.EMAIL,
      exchangeCodeForTokens: false,
    });
  });

  it("verification_data_for_non_email_authenticator_maps_to_failed", async () => {
    client.idx.proceed.mockResolvedValueOnce(verificationDataTx("phone_number", "sms"));
    await expect(idxPassword("pw")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Email authenticator but a method type we do not know: also failed.
    client.idx.proceed.mockResolvedValueOnce(verificationDataTx(IDX_AUTHENTICATOR.EMAIL, "voice"));
    await expect(idxPassword("pw")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(2);
  });

  it("verification_data_loop_is_bounded", async () => {
    // A policy that keeps asking to confirm the method never loops forever:
    // the user's own call plus exactly 3 automatic answers, then failed.
    client.idx.proceed.mockResolvedValue(verificationDataTx());
    await expect(idxPassword("pw")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(4);
    const steps = (client.idx.proceed.mock.calls as [{ step?: string }][]).map(([o]) => o.step);
    expect(steps).toEqual([
      IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
      IDX_REMEDIATION.VERIFICATION_DATA,
      IDX_REMEDIATION.VERIFICATION_DATA,
      IDX_REMEDIATION.VERIFICATION_DATA,
    ]);

    // The bound is shared: alternating "confirm the method" and "choose an
    // authenticator" still stops after 3 automatic answers in total.
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(verificationDataTx()) // the password answer
      .mockResolvedValueOnce(selectEmailTx())
      .mockResolvedValueOnce(verificationDataTx())
      .mockResolvedValueOnce(selectEmailTx())
      .mockResolvedValueOnce(codeTx()); // must never be reached
    await expect(idxPassword("pw")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(4);
    const mixed = (client.idx.proceed.mock.calls as [{ step?: string }][]).map(([o]) => o.step);
    expect(mixed).toEqual([
      IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
      IDX_REMEDIATION.VERIFICATION_DATA,
      IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      IDX_REMEDIATION.VERIFICATION_DATA,
    ]);
  });

  it("cancel_clears_saved_transaction", async () => {
    client.idx.cancel.mockResolvedValueOnce({ status: "CANCELED" });
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

    await expect(idxCancel()).resolves.toBeUndefined();
    expect(client.idx.cancel).toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
    expect(calls("/auth/signin/cancel")).toHaveLength(1);

    // Okta or the BFF failing must not block the user from starting over.
    vi.clearAllMocks();
    client.idx.canProceed.mockReturnValue(true);
    client.idx.cancel.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(idxCancel()).resolves.toBeUndefined();
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("password_is_not_stored_after_submit", async () => {
    const secret = "S3cret!Passw0rd";
    client.idx.proceed.mockResolvedValueOnce(codeTx());

    const result = await idxPassword(secret);

    expect(JSON.stringify(result)).not.toContain(secret);
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
    for (const store of [sessionStorage, localStorage]) {
      for (let i = 0; i < store.length; i++) {
        expect(store.getItem(store.key(i)!)).not.toContain(secret);
      }
    }
    // The password went to auth-js only, never to the BFF.
    expect(fetchMock).not.toHaveBeenCalled();
    // A later call does not resend it.
    client.idx.proceed.mockResolvedValueOnce(codeTx());
    await idxResendCode();
    expect(JSON.stringify(client.idx.proceed.mock.calls[1])).not.toContain(secret);
  });
});

// ---------------------------------------------------------------------------
// Passkey-first (synthetic values only). Shapes follow the auth-js 8.x types:
// select-authenticator options carry the authenticator on `relatesTo`; the
// WebAuthn challenge carries `contextualData.challengeData` and the enrolled
// credential ids sit in `context.authenticatorEnrollments`.
// ---------------------------------------------------------------------------

const PASSKEY_USER = "user@example.com";
const PASSKEY_MASKED = "u••••••@example.com";
const CHALLENGE = "c3ludGhldGljLWNoYWxsZW5nZQ"; // base64url, synthetic
const RP_ID = "login.example.com";
const CREDENTIAL_ID = "Y3JlZGVudGlhbC1zeW50aGV0aWM"; // base64url, synthetic

const WEBAUTHN_AUTHENTICATOR = {
  key: IDX_AUTHENTICATOR.WEBAUTHN,
  id: "aut-synthetic-webauthn",
  type: "security_key",
  contextualData: {
    challengeData: { challenge: CHALLENGE, userVerification: "preferred", rpId: RP_ID },
  },
};
const PASSWORD_AUTHENTICATOR = {
  key: IDX_AUTHENTICATOR.PASSWORD,
  id: "aut-synthetic-pw",
  type: "password",
};

function selectOf(keys: string[]) {
  return {
    name: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
    value: [
      {
        name: "authenticator",
        options: keys.map((key) => ({ label: key, value: {}, relatesTo: { key } })),
      },
    ],
  };
}

const passkeyContext = {
  user: { type: "object", value: { identifier: PASSKEY_USER } },
  authenticatorEnrollments: {
    type: "array",
    value: [
      {
        key: IDX_AUTHENTICATOR.WEBAUTHN,
        id: "aut-synthetic-webauthn",
        credentialId: CREDENTIAL_ID,
      },
      { key: IDX_AUTHENTICATOR.EMAIL, id: "aut-synthetic-email" },
    ],
  },
};

// After identify: Okta asks to choose; password and passkey are offered.
const passkeyFirstTx = (keys = [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]) =>
  ({
    status: "PENDING",
    nextStep: { name: IDX_REMEDIATION.SELECT_AUTHENTICATOR },
    neededToProceed: [selectOf(keys)],
    context: passkeyContext,
    actions: {},
  }) as unknown as IdxTransaction;

// A challenge for `authenticator`, with select-authenticator still offered so
// the user can switch method.
const challengeOf = (
  authenticator: object,
  messages: object[] = [],
  selectable: string[] = [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN],
) =>
  ({
    status: "PENDING",
    nextStep: { name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator },
    neededToProceed: [
      { name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, relatesTo: { value: authenticator } },
      selectOf(selectable),
    ],
    messages,
    context: passkeyContext,
    actions: {},
  }) as unknown as IdxTransaction;

const webauthnChallengeTx = (messages: object[] = []) =>
  challengeOf(WEBAUTHN_AUTHENTICATOR, messages);
const passwordChallengeTx = () => challengeOf(PASSWORD_AUTHENTICATOR);

// What getPasskey() (src/lib/webauthn.ts) returns: base64url strings.
const ASSERTION = {
  id: "cred-synthetic",
  rawId: "cred-synthetic",
  type: "public-key",
  response: {
    clientDataJSON: "AQID-_8", // bytes 01 02 03 fb ff
    authenticatorData: "BAUG", // bytes 04 05 06
    signature: "-_-_", // bytes fb ff bf
    userHandle: "dXNlci1oYW5kbGU",
  },
};

const PASSKEY_OPTIONS = {
  challenge: CHALLENGE,
  rpId: RP_ID,
  userVerification: "preferred",
  allowCredentials: [{ type: "public-key", id: CREDENTIAL_ID }],
};

function proceedCalls(): Record<string, unknown>[] {
  return (client.idx.proceed.mock.calls as [Record<string, unknown>][]).map(([o]) => o);
}

describe("oktaIdxTransport passkey", () => {
  it("passkey_options_built_from_challenge_data", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(passkeyFirstTx()) // read the saved transaction
      .mockResolvedValueOnce(webauthnChallengeTx()); // passkey selected

    await expect(idxPasskeyOptions()).resolves.toEqual({
      step: "passkey",
      maskedEmail: PASSKEY_MASKED,
      hasPasskey: true,
      passkeyOptions: PASSKEY_OPTIONS,
    });
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false, exchangeCodeForTokens: false }),
      {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.WEBAUTHN,
        exchangeCodeForTokens: false,
      },
    ]);

    // Already on the WebAuthn challenge (a retry after a cancelled prompt):
    // the options come from it, the authenticator is not selected again.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(webauthnChallengeTx());
    await expect(idxPasskeyOptions()).resolves.toMatchObject({
      step: "passkey",
      passkeyOptions: PASSKEY_OPTIONS,
    });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("passkey_options_fail_closed_when_unexpected", async () => {
    // Passkey not offered: never a passkey step, nothing selected.
    client.idx.proceed.mockResolvedValueOnce(passkeyFirstTx([IDX_AUTHENTICATOR.PASSWORD]));
    await expect(idxPasskeyOptions()).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Selected, but Okta sent no challenge data.
    client.idx.proceed
      .mockResolvedValueOnce(passkeyFirstTx())
      .mockResolvedValueOnce(challengeOf({ key: IDX_AUTHENTICATOR.WEBAUTHN, id: "aut-x" }));
    await expect(idxPasskeyOptions()).resolves.toEqual({ step: "failed" });

    // The saved transaction already ended (locked): mapped, not a bare failed.
    client.idx.clearTransactionMeta.mockClear();
    client.idx.proceed.mockResolvedValueOnce({
      status: "TERMINAL",
      neededToProceed: [],
      messages: [{ message: "x", class: "ERROR", i18n: { key: IDX_MESSAGE_KEYS.LOCKED[0] } }],
      actions: {},
    } as unknown as IdxTransaction);
    await expect(idxPasskeyOptions()).resolves.toEqual({ step: "locked" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(4);
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();

    // No saved transaction.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxPasskeyOptions()).resolves.toEqual({ step: "failed" });
    await expect(idxSwitchMethod("password")).resolves.toEqual({ step: "failed" });
  });

  it("passkey_assertion_is_translated_to_idx_credentials", async () => {
    client.idx.proceed.mockResolvedValueOnce(webauthnChallengeTx());

    await idxPasskeySignin(ASSERTION);

    // clientDataJSON -> clientData, authenticatorData -> authenticatorData,
    // signature -> signatureData, in the encoding OktaAuth.webauthn.getAssertion
    // produces (auth-js bufferToBase64Url: standard base64). Nothing else
    // (id, userHandle) is sent.
    expect(proceedCalls()).toEqual([
      {
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        credentials: {
          clientData: "AQID+/8=",
          authenticatorData: "BAUG",
          signatureData: "+/+/",
        },
        exchangeCodeForTokens: false,
      },
    ]);
    expect(fetchMock).not.toHaveBeenCalled();
    for (const store of [sessionStorage, localStorage]) {
      for (let i = 0; i < store.length; i++) {
        expect(store.getItem(store.key(i)!)).not.toContain("AQID");
      }
    }

    // A credential missing a field never reaches Okta.
    client.idx.proceed.mockReset();
    await expect(
      idxPasskeySignin({ ...ASSERTION, response: { clientDataJSON: "AQID" } }),
    ).resolves.toEqual({ step: "failed" });
    await expect(idxPasskeySignin({})).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).not.toHaveBeenCalled();
  });

  it("valid_passkey_completes_via_bff_and_returns_done", async () => {
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockResolvedValueOnce(json({ step: "done", redirectTo: "/onboarding" }));

    await expect(idxPasskeySignin(ASSERTION)).resolves.toEqual({
      step: "done",
      redirectTo: "/onboarding",
    });

    const [[, init]] = calls("/auth/signin/okta/complete");
    expect(JSON.parse(String(init.body))).toEqual({
      state: STATE,
      interactionCode: INTERACTION_CODE,
      codeVerifier: CODE_VERIFIER,
    });
    // The assertion went to auth-js only, never to the BFF.
    expect(String(init.body)).not.toContain("AQID");
    for (const options of proceedCalls()) expect(options.exchangeCodeForTokens).toBe(false);
    expect(client.token.exchangeCodeForTokens).not.toHaveBeenCalled();
    expect(client.tokenManager.setTokens).not.toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("rejected_assertion_maps_to_passkey_failed", async () => {
    // Okta answers with the WebAuthn challenge again plus an error.
    client.idx.proceed.mockResolvedValueOnce(
      webauthnChallengeTx([
        { message: "x", class: "ERROR", i18n: { key: IDX_MESSAGE_KEYS.PASSKEY_REJECTED[0] } },
      ]),
    );

    await expect(idxPasskeySignin(ASSERTION)).resolves.toEqual({
      step: "passkey",
      maskedEmail: PASSKEY_MASKED,
      hasPasskey: true,
      error: "passkey_failed",
    });
    // The transaction is kept: the user can retry or switch to the password.
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();
    expect(client.idx.cancel).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();

    // auth-js throwing is failed, never an unhandled rejection.
    client.idx.proceed.mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxPasskeySignin(ASSERTION)).resolves.toEqual({ step: "failed" });
  });

  it("switch_to_password_selects_password_authenticator", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(webauthnChallengeTx()) // read the saved transaction
      .mockResolvedValueOnce(passwordChallengeTx()); // password selected

    await expect(idxSwitchMethod("password")).resolves.toEqual({
      step: "password",
      maskedEmail: PASSKEY_MASKED,
      hasPasskey: true,
    });
    expect(proceedCalls()[1]).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      authenticator: IDX_AUTHENTICATOR.PASSWORD,
      exchangeCodeForTokens: false,
    });

    // And back to the passkey from the password screen.
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(passwordChallengeTx())
      .mockResolvedValueOnce(webauthnChallengeTx());
    await expect(idxSwitchMethod("passkey")).resolves.toEqual({
      step: "passkey",
      maskedEmail: PASSKEY_MASKED,
      hasPasskey: true,
    });
    expect(proceedCalls()[1]).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      authenticator: IDX_AUTHENTICATOR.WEBAUTHN,
      exchangeCodeForTokens: false,
    });

    // Already on the requested method: nothing is selected again.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(passwordChallengeTx());
    await expect(idxSwitchMethod("password")).resolves.toMatchObject({ step: "password" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Passkey not offered: failed, nothing selected.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(passkeyFirstTx([IDX_AUTHENTICATOR.PASSWORD]));
    await expect(idxSwitchMethod("passkey")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
  });

  it("passkey_cancelled_keeps_fallback_to_password", async () => {
    fetchMock
      .mockResolvedValueOnce(json({ step: "idx", state: STATE }))
      .mockResolvedValueOnce(json({ step: "done", redirectTo: "/onboarding" }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed
      .mockResolvedValueOnce(passkeyFirstTx()) // identify: password or passkey
      .mockResolvedValueOnce(passkeyFirstTx()) // passkey screen reads the state
      .mockResolvedValueOnce(passkeyFirstTx()) // options: read
      .mockResolvedValueOnce(webauthnChallengeTx()) // options: passkey selected
      // (the user cancels the browser prompt: no call)
      .mockResolvedValueOnce(webauthnChallengeTx()) // refetch on focus
      .mockResolvedValueOnce(webauthnChallengeTx()) // "use password": read
      .mockResolvedValueOnce(passwordChallengeTx()) // "use password": selected
      .mockResolvedValueOnce(successTx()); // password accepted

    // The passkey is offered: the first screen is the passkey, nothing auto-picked.
    await expect(idxIdentify(PASSKEY_USER)).resolves.toEqual({
      step: "passkey",
      maskedEmail: PASSKEY_MASKED,
      hasPasskey: true,
    });
    await expect(idxState()).resolves.toMatchObject({ step: "passkey" });
    await expect(idxPasskeyOptions()).resolves.toMatchObject({ step: "passkey" });
    const clearsBefore = client.idx.clearTransactionMeta.mock.calls.length;

    // Prompt cancelled in the browser; the attempt is still alive.
    await expect(idxState()).resolves.toMatchObject({ step: "passkey" });
    await expect(idxSwitchMethod("password")).resolves.toMatchObject({ step: "password" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(clearsBefore);
    expect(client.idx.cancel).not.toHaveBeenCalled();

    await expect(idxPassword("synthetic-password")).resolves.toEqual({
      step: "done",
      redirectTo: "/onboarding",
    });
    expect(proceedCalls().map((o) => o.step)).toEqual([
      IDX_REMEDIATION.IDENTIFY,
      undefined,
      undefined,
      IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      undefined,
      undefined,
      IDX_REMEDIATION.SELECT_AUTHENTICATOR,
      IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
    ]);
  });

  it("passkey_not_offered_after_identify_keeps_password_first", async () => {
    // Enrolled passkey, but the policy offers only the password.
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed
      .mockResolvedValueOnce(passkeyFirstTx([IDX_AUTHENTICATOR.PASSWORD]))
      .mockResolvedValueOnce(challengeOf(PASSWORD_AUTHENTICATOR, [], [IDX_AUTHENTICATOR.PASSWORD]));
    const result = await idxIdentify(PASSKEY_USER);
    expect(result).toEqual({ step: "password", maskedEmail: PASSKEY_MASKED, hasPasskey: false });
    expect(proceedCalls()[1]).toMatchObject({ authenticator: IDX_AUTHENTICATOR.PASSWORD });
  });
});

// ---------------------------------------------------------------------------
// Activation (invitation link). Synthetic values only. Shapes follow the
// auth-js 8.x types (select-authenticator-enroll options with `relatesTo`;
// enroll-authenticator with the authenticator on `relatesTo`, the WebAuthn one
// carrying `contextualData.activationData`).
// ---------------------------------------------------------------------------

const ACTIVATION_TOKEN = "synthetic-activation-token-1";
const ACTIVATION_STATE = "activation-state-1";
const INVITEE = "invitee@example.com";
const ACTIVATION_CHALLENGE = "Y2hhbGxlbmdlLXN5bnRoZXRpYw"; // base64url "challenge-synthetic"
const ACTIVATION_USER_ID = "dXNlci1zeW50aGV0aWM"; // base64url "user-synthetic"
const ENROLLED_CREDENTIAL_ID = "Y3JlZGVudGlhbC1zeW50aGV0aWM"; // base64url, synthetic
const ACTIVATION_META = { state: ACTIVATION_STATE, activationToken: ACTIVATION_TOKEN };

// A fresh invitee: Okta lists only the email as enrolled (it comes with the account).
const activationContext = {
  user: { type: "object", value: { identifier: INVITEE } },
  authenticatorEnrollments: {
    type: "array",
    value: [{ key: IDX_AUTHENTICATOR.EMAIL, id: "eae-synthetic" }],
  },
};
// After the password: Okta lists it as enrolled too (also after a reload).
const passwordContext = {
  ...activationContext,
  authenticatorEnrollments: {
    type: "array",
    value: [
      { key: IDX_AUTHENTICATOR.EMAIL, id: "eae-synthetic" },
      { key: IDX_AUTHENTICATOR.PASSWORD, id: "lae-synthetic-pw" },
    ],
  },
};

const enrollChoiceOf = (keys: string[]) => ({
  name: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
  value: [
    {
      name: "authenticator",
      options: keys.map((key) => ({
        label: key,
        value: { form: { value: [{ name: "id", value: `aut-${key}` }] } },
        relatesTo: { key, id: `aut-${key}` },
      })),
    },
  ],
});

// Okta's list of authenticators still to enrol; the transport picks from it.
const ALL_THREE = [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN, IDX_AUTHENTICATOR.EMAIL];
const chooseTx = (keys: string[] = ALL_THREE, context: object = activationContext) =>
  ({
    status: "PENDING",
    neededToProceed: [enrollChoiceOf(keys)],
    context,
    actions: {},
  }) as unknown as IdxTransaction;

const ACTIVATION_DATA = {
  challenge: ACTIVATION_CHALLENGE,
  rp: { name: "Example Org" },
  user: { id: ACTIVATION_USER_ID, name: INVITEE, displayName: "Synthetic Invitee" },
  pubKeyCredParams: [
    { type: "public-key", alg: -7 },
    { type: "public-key", alg: -257 },
  ],
  attestation: "direct",
  authenticatorSelection: { userVerification: "preferred", requireResidentKey: false },
};

// The creation options createPasskey (src/lib/webauthn.ts) takes, built from ACTIVATION_DATA by
// OktaAuth.webauthn.buildCredentialCreationOptions and re-encoded base64url.
const CREATION_OPTIONS = {
  challenge: ACTIVATION_CHALLENGE,
  rp: ACTIVATION_DATA.rp,
  user: ACTIVATION_DATA.user,
  pubKeyCredParams: ACTIVATION_DATA.pubKeyCredParams,
  attestation: ACTIVATION_DATA.attestation,
  authenticatorSelection: ACTIVATION_DATA.authenticatorSelection,
  excludeCredentials: [],
};

// Enrolling `authenticator`; Okta's list is still offered next to it.
const enrollingTx = (
  authenticator: object,
  messages: object[] = [],
  listed: string[] = ALL_THREE,
  context: object = activationContext,
) => {
  const relatesTo = { type: "object", value: authenticator };
  return {
    status: "PENDING",
    neededToProceed: [
      { name: IDX_REMEDIATION.ENROLL_AUTHENTICATOR, relatesTo },
      enrollChoiceOf(listed),
    ],
    messages,
    context: { ...context, currentAuthenticator: relatesTo },
    actions: {},
  } as unknown as IdxTransaction;
};
const PASSKEY_AUTHENTICATOR = {
  key: IDX_AUTHENTICATOR.WEBAUTHN,
  id: `aut-${IDX_AUTHENTICATOR.WEBAUTHN}`,
  contextualData: { activationData: ACTIVATION_DATA },
};
const enrollPasswordTx = () =>
  enrollingTx({ key: IDX_AUTHENTICATOR.PASSWORD, id: `aut-${IDX_AUTHENTICATOR.PASSWORD}` });
// After the password: the passkey enrolment, with the email still listed beside it.
const enrollPasskeyTx = (
  listed: string[] = [IDX_AUTHENTICATOR.WEBAUTHN, IDX_AUTHENTICATOR.EMAIL],
  context: object = passwordContext,
) => enrollingTx(PASSKEY_AUTHENTICATOR, [], listed, context);
const enrollEmailTx = (messages: object[] = []) =>
  ({
    status: "PENDING",
    neededToProceed: [
      {
        name: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
        relatesTo: { type: "object", value: { key: IDX_AUTHENTICATOR.EMAIL, id: "aut-email" } },
      },
    ],
    messages,
    context: activationContext,
    actions: {},
  }) as unknown as IdxTransaction;
const emailOnlyChoiceTx = () =>
  ({
    status: "PENDING",
    neededToProceed: [enrollChoiceOf([IDX_AUTHENTICATOR.EMAIL])],
    context: activationContext,
    actions: {},
  }) as unknown as IdxTransaction;
const errorOf = (key: string) => ({ message: "x", class: "ERROR", i18n: { key } });
const withSkip = (tx: IdxTransaction) =>
  ({
    ...(tx as unknown as object),
    neededToProceed: [...(tx.neededToProceed ?? []), { name: IDX_REMEDIATION.SKIP }],
  }) as unknown as IdxTransaction;

function startActivationMocks(first: IdxTransaction) {
  fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
  client.idx.start.mockResolvedValueOnce(first);
}

// The link: Okta's list, the password chosen for the user (step 1 of 3).
function startToPassword(first: IdxTransaction = chooseTx()) {
  startActivationMocks(first);
  client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
  return idxActivationStart(ACTIVATION_TOKEN);
}

const selectedEnrol = (authenticator: string) => ({
  step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
  authenticator,
  exchangeCodeForTokens: false,
});

describe("oktaIdxTransport activation", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("activation_token_starts_flow_and_selects_the_password_first", async () => {
    await expect(startToPassword()).resolves.toEqual({ step: "create_password" });

    // Exactly these: no maxAge (max_age is for sign-in only, D14).
    expect(client.idx.start).toHaveBeenCalledWith({
      activationToken: ACTIVATION_TOKEN,
      state: ACTIVATION_STATE,
      exchangeCodeForTokens: false,
    });
    // A transaction saved for an earlier attempt or user is dropped first.
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta.mock.invocationCallOrder[0]).toBeLessThan(
      client.idx.start.mock.invocationCallOrder[0] ?? 0,
    );
    // There is no method choice: the password is selected for the user.
    expect(proceedCalls()).toEqual([selectedEnrol(IDX_AUTHENTICATOR.PASSWORD)]);

    // Whatever order Okta lists them in.
    await idxCancel();
    client.idx.proceed.mockReset();
    await expect(
      startToPassword(
        chooseTx([IDX_AUTHENTICATOR.WEBAUTHN, IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.PASSWORD]),
      ),
    ).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls()).toEqual([selectedEnrol(IDX_AUTHENTICATOR.PASSWORD)]);
  });

  it("activation_start_calls_bff_before_okta_and_never_requests_tokens", async () => {
    await startToPassword();

    const [[url, init]] = calls("/auth/signin/okta/activation/start");
    expect(url).toBe("/auth/signin/okta/activation/start");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    // The token goes to auth-js only, never to the BFF.
    expect(JSON.parse(String(init.body))).toEqual({});
    expect(fetchMock.mock.invocationCallOrder[0]).toBeLessThan(
      client.idx.start.mock.invocationCallOrder[0] ?? 0,
    );
    expect(client.token.exchangeCodeForTokens).not.toHaveBeenCalled();
    expect(client.token.getWithoutPrompt).not.toHaveBeenCalled();
    expect(client.tokenManager.setTokens).not.toHaveBeenCalled();
    expect(client.tokenManager.add).not.toHaveBeenCalled();
    // Our code does not write the token to web storage. (auth-js, faked here,
    // does keep it in its own saved transaction meta in sessionStorage until
    // the flow ends or is cancelled; this test cannot and does not cover that.)
    for (const store of [sessionStorage, localStorage]) {
      for (let i = 0; i < store.length; i++) {
        expect(store.getItem(store.key(i)!)).not.toContain(ACTIVATION_TOKEN);
      }
    }

    // BFF refuses, or answers without a state: Okta is never called.
    vi.clearAllMocks();
    fetchMock.mockResolvedValueOnce(json({ detail: "forbidden" }, 403));
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    fetchMock.mockResolvedValueOnce(json({ step: "idx" }));
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    expect(client.idx.start).not.toHaveBeenCalled();

    // auth-js throwing: failed, never an unhandled rejection.
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
    client.idx.start.mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
  });

  // Okta throttles opening an attempt too: a 429 on start is "too many attempts" (an ApiError
  // 429 the screens turn into that message), not the generic failed screen.
  it.each([{ status: 429 }, { xhr: { status: 429 } }, { resp: { status: 429 } }])(
    "a_429_when_okta_opens_the_attempt_becomes_an_api_429_%o",
    async (shape) => {
      const tooMany = () => Object.assign(new Error("Too many requests"), shape);
      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
      client.idx.start.mockRejectedValueOnce(tooMany());
      await expect(idxIdentify(EMAIL_ADDRESS)).rejects.toMatchObject({
        name: "ApiError",
        status: 429,
      });

      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
      client.idx.start.mockRejectedValueOnce(tooMany());
      await expect(idxActivationStart(ACTIVATION_TOKEN)).rejects.toMatchObject({
        name: "ApiError",
        status: 429,
      });
    },
  );

  it("a_start_that_fails_without_429_is_still_failed", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
    client.idx.start.mockRejectedValueOnce(Object.assign(new Error("boom"), { status: 500 }));

    await expect(idxIdentify(EMAIL_ADDRESS)).resolves.toEqual({ step: "failed" });
  });

  it("used_activation_token_maps_to_invitation_expired", async () => {
    startActivationMocks({
      status: "TERMINAL",
      neededToProceed: [],
      messages: [errorOf(IDX_MESSAGE_KEYS.ACTIVATION_TOKEN_INVALID[0])],
      actions: {},
    } as unknown as IdxTransaction);

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({
      step: "invitation_expired",
    });
    // Before the start, and again: nothing to resume.
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(2);
  });

  it("already_active_account_maps_to_existing_account", async () => {
    startActivationMocks(challengeOf(PASSWORD_AUTHENTICATOR, [], [IDX_AUTHENTICATOR.PASSWORD]));

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({
      step: "existing_account",
      maskedEmail: PASSKEY_MASKED,
    });
    // Not continued as a sign-in from here: the user signs in from /login.
    expect(client.idx.proceed).not.toHaveBeenCalled();
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(2);
  });

  it("passkey_options_select_the_passkey_or_read_the_current_enrolment", async () => {
    // On Okta's list after the password: the passkey is selected, options built.
    client.idx.proceed
      .mockResolvedValueOnce(
        chooseTx([IDX_AUTHENTICATOR.WEBAUTHN, IDX_AUTHENTICATOR.EMAIL], passwordContext),
      )
      .mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationPasskeyOptions()).resolves.toEqual({
      step: "create_passkey",
      passkeyOptions: CREATION_OPTIONS,
    });
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false, exchangeCodeForTokens: false }),
      selectedEnrol(IDX_AUTHENTICATOR.WEBAUTHN),
    ]);

    // Already enrolling the passkey (a refresh, or Try again): read, not reselected.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationPasskeyOptions()).resolves.toEqual({
      step: "create_passkey",
      passkeyOptions: CREATION_OPTIONS,
    });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // A passkey Okta already lists is excluded from the new one.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(
      enrollPasskeyTx(undefined, {
        ...activationContext,
        authenticatorEnrollments: {
          type: "array",
          value: [
            { key: IDX_AUTHENTICATOR.EMAIL, id: "eae-synthetic" },
            {
              key: IDX_AUTHENTICATOR.WEBAUTHN,
              id: "fwf-synthetic",
              credentialId: ENROLLED_CREDENTIAL_ID,
            },
          ],
        },
      }),
    );
    await expect(idxActivationPasskeyOptions()).resolves.toMatchObject({
      passkeyOptions: { excludeCredentials: [{ type: "public-key", id: ENROLLED_CREDENTIAL_ID }] },
    });

    // Okta sent no activation data: failed, not a passkey screen without options.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(
      enrollingTx({ key: IDX_AUTHENTICATOR.WEBAUTHN, id: "aut-x" }, [], [], passwordContext),
    );
    await expect(idxActivationPasskeyOptions()).resolves.toEqual({ step: "failed" });

    // Somewhere else (the password step): shown, nothing selected.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationPasskeyOptions()).resolves.toEqual({ step: "create_password" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // No saved transaction.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationPasskeyOptions()).resolves.toEqual({ step: "failed" });
  });

  it("skipping_the_passkey_selects_the_email_instead", async () => {
    // This device cannot create a passkey: the email is chosen from Okta's list.
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationSkipPasskey()).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false }),
      selectedEnrol(IDX_AUTHENTICATOR.EMAIL),
    ]);
    // The code screen mounting (state read) stays on it.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toMatchObject({ step: "enroll_mfa" });

    // Only a skip offered (the email is already enrolled): skipped; Okta finishes.
    await idxCancel();
    client.idx.proceed.mockReset();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(withSkip(enrollPasskeyTx([IDX_AUTHENTICATOR.WEBAUTHN])))
      .mockResolvedValueOnce(successTx());
    await expect(idxActivationSkipPasskey()).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });

    // Neither the email nor a skip offered (the passkey is required in Okta): failed.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx([IDX_AUTHENTICATOR.WEBAUTHN]));
    await expect(idxActivationSkipPasskey()).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Okta already moved on to the email code (a second tab, a late response): the email is not
    // on offer and there is no skip, but the activation is not failed. It shows where it is.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationSkipPasskey()).resolves.toMatchObject({ step: "enroll_mfa" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Before the password: nothing skipped, the password step shows.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationSkipPasskey()).resolves.toEqual({ step: "create_password" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
  });

  it("email_code_before_the_password_then_the_password", async () => {
    // A policy that asks for the email first: enrolled for the user, code sent.
    startActivationMocks(emailOnlyChoiceTx());
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
    expect(proceedCalls()).toEqual([selectedEnrol(IDX_AUTHENTICATOR.EMAIL)]);

    // Wrong code: same screen with the error.
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx()) // read: on the email enrolment
      .mockResolvedValueOnce(enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.INVALID_CODE[0])]));
    await expect(idxActivationMfa("000000")).resolves.toMatchObject({
      step: "enroll_mfa",
      error: "invalid_code",
      attempt: 1,
      maxAttempts: 3,
    });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
      verificationCode: "000000",
      exchangeCodeForTokens: false,
    });

    // A second wrong code counts up.
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.INVALID_CODE[0])]));
    await expect(idxActivationMfa("111111")).resolves.toMatchObject({
      error: "invalid_code",
      attempt: 2,
      maxAttempts: 3,
    });

    // Resend: same screen.
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx()) // read: on the email enrolment
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationMfaResend()).resolves.toMatchObject({ step: "enroll_mfa" });
    expect(proceedCalls().at(-1)).toEqual({ resend: true, exchangeCodeForTokens: false });

    // Right code: Okta lists the rest, the password is selected for the user.
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]))
      .mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls().at(-1)).toEqual(selectedEnrol(IDX_AUTHENTICATOR.PASSWORD));

    // Too many wrong codes: the locked screen, transaction dropped.
    client.idx.clearTransactionMeta.mockClear();
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce({
      status: "TERMINAL",
      neededToProceed: [],
      messages: [errorOf(IDX_MESSAGE_KEYS.LOCKED[0])],
      actions: {},
    } as unknown as IdxTransaction);
    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "verification_locked" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();

    // Not on an email code step: nothing is submitted, the current step shows.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "create_password" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
  });

  it("activation_auto_steps_are_bounded_and_fail_closed", async () => {
    // A policy that keeps asking to enrol the email never loops forever.
    startActivationMocks(emailOnlyChoiceTx());
    client.idx.proceed.mockResolvedValue(emailOnlyChoiceTx());
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(3);

    // A remediation we do not know: failed.
    client.idx.proceed.mockReset();
    startActivationMocks(pending("enroll-profile"));
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).not.toHaveBeenCalled();
  });

  it("activation_state_read_stays_on_activation_screens", async () => {
    // Saved transaction started from an invitation link: a state read maps it
    // as an activation (the sign-in map would fail on an enrolment).
    await startToPassword();
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);

    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxState()).resolves.toEqual({ step: "create_password" });
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    // No passkey options on a state read (they hold the user's name).
    await expect(idxState()).resolves.toEqual({ step: "create_passkey" });
    expect(
      proceedCalls()
        .slice(1)
        .every((o) => o.autoRemediate === false),
    ).toBe(true);

    // A sign-in transaction on an enrolment (an account whose factors were reset, MPL344-D1) is
    // handed to the same set-up screens.
    client.idx.getSavedTransactionMeta.mockReturnValue({ state: STATE });
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxState()).resolves.toEqual({ step: "create_password" });
  });

  it("activation_is_detected_before_the_saved_transaction_is_read", async () => {
    // auth-js may clear its saved meta while reading (terminal success or
    // cancel): the activation check uses the meta as it was before the read.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockImplementationOnce(() => {
      // The read itself drops the saved meta.
      client.idx.getSavedTransactionMeta.mockReturnValue(undefined);
      return Promise.resolve(enrollPasswordTx());
    });

    await expect(idxState()).resolves.toEqual({ step: "create_password" });
  });

  it("locked_while_pending_clears_saved_transaction", async () => {
    client.idx.clearTransactionMeta.mockClear();
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx()) // read: on the email enrolment
      .mockResolvedValueOnce(enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.LOCKED[0])]));

    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "verification_locked" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("resend_only_on_an_email_code_step", async () => {
    // No saved transaction: failed, nothing sent.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationMfaResend()).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).not.toHaveBeenCalled();

    // Not on an email code step: the current step, no resend.
    client.idx.canProceed.mockReturnValue(true);
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMfaResend()).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls()).toEqual([expect.objectContaining({ autoRemediate: false })]);
  });

  // Okta's /interact answers 400 for a made-up token (live run); auth-js
  // turns that into a thrown OAuthError (OAuth-shaped body) or AuthApiError
  // (any other body), with the HTTP answer on `resp` / `xhr`.
  const interact400 = () =>
    new OAuthError("invalid_request", "synthetic description", {
      status: 400,
      responseText: "{}",
    } as never);

  it("invalid_activation_token_400_maps_to_invitation_expired", async () => {
    // Earlier passkey failure in this tab, then a bad link: the memory resets.
    await startToPassword();
    await expect(idxActivationPasskey({})).resolves.toEqual({
      step: "create_passkey",
      error: "passkey_failed",
    });

    const rejections: unknown[] = [
      interact400(),
      new AuthApiError({ errorSummary: "synthetic" }, { status: 400, responseText: "{}" } as never),
      // Wrapped by something on the way.
      new Error("wrapped", { cause: interact400() }),
    ];
    for (const rejection of rejections) {
      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
      client.idx.start.mockRejectedValueOnce(rejection);
      await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({
        step: "invitation_expired",
      });
    }
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationPasskeyOptions()).resolves.toEqual({
      step: "create_passkey",
      passkeyOptions: CREATION_OPTIONS,
    });
  });

  it("network_error_on_activation_start_still_maps_to_failed", async () => {
    const rejections: unknown[] = [
      new TypeError("Failed to fetch"),
      // What auth-js makes of a fetch exception (no HTTP answer).
      new AuthApiError({ errorSummary: "Failed to fetch" }),
    ];
    for (const rejection of rejections) {
      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
      client.idx.start.mockRejectedValueOnce(rejection);
      await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    }
  });

  // A 429 is not here on purpose: it is "too many attempts" (see the 429 tests above).
  it("server_error_on_activation_start_still_maps_to_failed", async () => {
    const rejections: unknown[] = [
      new AuthApiError({ errorSummary: "Unknown error" }, { status: 500 } as never),
      new OAuthError("server_error", "synthetic", { status: 503 } as never),
      new AuthApiError({ errorSummary: "x" }, { status: 401 } as never),
    ];
    for (const rejection of rejections) {
      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
      client.idx.start.mockRejectedValueOnce(rejection);
      await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    }
  });

  it("bff_403_on_activation_start_still_maps_to_failed", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "forbidden" }, 403));
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    // A 400 from our own BFF is not a rejected token either.
    fetchMock.mockResolvedValueOnce(json({ detail: "bad" }, 400));
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    expect(client.idx.start).not.toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------------------
// Activation in order: the password (step 1), the passkey (step 2), then the
// emailed 6-digit code (step 3). Shapes follow auth-js 8.x (EnrollAuthenticator
// with OktaPassword / WebauthnEnrollment / VerificationCodeAuthenticator,
// SelectAuthenticatorEnroll, Skip). Synthetic values only.
// ---------------------------------------------------------------------------

const NEW_PASSWORD = "Synthetic-Passw0rd!";
const INVITEE_MASKED = "i••••••@example.com";

const passwordRejectedTx = (keys: string[]) =>
  enrollingTx(
    { key: IDX_AUTHENTICATOR.PASSWORD, id: `aut-${IDX_AUTHENTICATOR.PASSWORD}` },
    keys.map(errorOf),
  );
// After the email code, Okta offers an optional authenticator with a skip.
const optionalPasskeyTx = () =>
  ({
    status: "PENDING",
    neededToProceed: [enrollChoiceOf([IDX_AUTHENTICATOR.WEBAUTHN]), { name: IDX_REMEDIATION.SKIP }],
    context: activationContext,
    actions: {},
  }) as unknown as IdxTransaction;
const lockedTx = (status: string) =>
  ({
    status,
    neededToProceed: [],
    messages: [errorOf(IDX_MESSAGE_KEYS.LOCKED[0])],
    actions: {},
  }) as unknown as IdxTransaction;

// Step 1: the password is submitted; Okta lists the rest, the passkey is selected.
async function passwordAccepted(password = NEW_PASSWORD) {
  client.idx.proceed
    .mockResolvedValueOnce(enrollPasswordTx()) // read: on the password enrolment
    .mockResolvedValueOnce(
      chooseTx([IDX_AUTHENTICATOR.WEBAUTHN, IDX_AUTHENTICATOR.EMAIL], passwordContext),
    ) // password saved, the rest listed
    .mockResolvedValueOnce(enrollPasskeyTx()); // passkey selected
  return idxActivationPassword(password);
}

// What createPasskey() (src/lib/webauthn.ts) returns: base64url strings.
const ATTESTATION = {
  id: "new-cred-synthetic",
  rawId: "new-cred-synthetic",
  type: "public-key",
  response: {
    clientDataJSON: "AQID-_8", // bytes 01 02 03 fb ff
    attestationObject: "-_-_", // bytes fb ff bf
    transports: ["internal", "hybrid"],
  },
};

// Step 2: the passkey is submitted; Okta asks for the email, selected, code sent.
async function passkeyAccepted() {
  client.idx.proceed
    .mockResolvedValueOnce(enrollPasskeyTx()) // read: on the passkey enrolment
    .mockResolvedValueOnce(emailOnlyChoiceTx()) // passkey saved, enrol the email
    .mockResolvedValueOnce(enrollEmailTx()); // email selected, code sent
  return idxActivationPasskey(ATTESTATION);
}

// Steps 1 and 2: on the emailed code (step 3).
async function setupToCode() {
  await passwordAccepted();
  return passkeyAccepted();
}

describe("oktaIdxTransport activation password, passkey, code", () => {
  afterEach(async () => {
    // Drop the in-memory activation state so it cannot leak into another test.
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("password_accepted_moves_to_the_passkey", async () => {
    await expect(passwordAccepted()).resolves.toEqual({
      step: "create_passkey",
      passkeyOptions: CREATION_OPTIONS,
    });
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false, exchangeCodeForTokens: false }),
      {
        step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
        password: NEW_PASSWORD,
        exchangeCodeForTokens: false,
      },
      selectedEnrol(IDX_AUTHENTICATOR.WEBAUTHN),
    ]);
    // The password goes to auth-js only.
    expect(fetchMock).not.toHaveBeenCalled();

    // The passkey screen mounting (state read) stays on it, without options.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxState()).resolves.toEqual({ step: "create_passkey" });

    // Okta offers no passkey after the password: straight to the emailed code.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(emailOnlyChoiceTx())
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
    });
    expect(proceedCalls().at(-1)).toEqual(selectedEnrol(IDX_AUTHENTICATOR.EMAIL));

    // Not on the password enrolment: nothing is submitted, the current step shows.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({
      step: "create_passkey",
      passkeyOptions: CREATION_OPTIONS,
    });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // No saved transaction: failed.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({ step: "failed" });

    // auth-js throwing: failed, never an unhandled rejection.
    client.idx.canProceed.mockReturnValue(true);
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({ step: "failed" });
  });

  it("passkey_accepted_moves_to_the_emailed_code", async () => {
    await passwordAccepted();
    await expect(passkeyAccepted()).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
    });
    expect(proceedCalls().slice(-2)).toEqual([
      expect.objectContaining({
        step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
        credentials: expect.anything(),
      }),
      selectedEnrol(IDX_AUTHENTICATOR.EMAIL),
    ]);

    // The code screen mounting (state read) stays on it.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toEqual({ step: "enroll_mfa", maskedEmail: INVITEE_MASKED });

    // Email already enrolled: Okta challenges it (choose it, confirm the email
    // method, code sent). Answered for the user, same screen.
    await idxCancel();
    client.idx.proceed.mockReset();
    await passwordAccepted();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockResolvedValueOnce(selectEmailTx())
      .mockResolvedValueOnce(verificationDataTx())
      .mockResolvedValueOnce(codeTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: "a••••••@patelophthalmology.com",
    });
    expect(proceedCalls().slice(-2)).toEqual([
      {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
        exchangeCodeForTokens: false,
      },
      {
        step: IDX_REMEDIATION.VERIFICATION_DATA,
        methodType: IDX_METHOD.EMAIL,
        exchangeCodeForTokens: false,
      },
    ]);
  });

  it("okta_policy_rejection_keeps_create_password_with_error", async () => {
    const ruleKey = Object.keys(IDX_PASSWORD_RULE_KEYS)[0]!;
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(passwordRejectedTx([IDX_MESSAGE_KEYS.PASSWORD_POLICY[0], ruleKey]));

    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({
      step: "create_password",
      error: "password_policy",
      failedRules: [IDX_PASSWORD_RULE_KEYS[ruleKey]],
    });
    // Progress kept: the transaction stays, nothing is auto-answered.
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();
    expect(client.idx.proceed).toHaveBeenCalledTimes(2);

    // Still on the password screen: a state read shows it, and a stronger
    // password then goes through to the passkey.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxState()).resolves.toEqual({ step: "create_password" });
    await expect(passwordAccepted()).resolves.toMatchObject({ step: "create_passkey" });
  });

  it("unmapped_policy_rejection_keeps_create_password_with_empty_failed_rules", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(passwordRejectedTx([IDX_MESSAGE_KEYS.PASSWORD_POLICY[0]]));
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({
      step: "create_password",
      error: "password_policy",
      failedRules: [],
    });

    // An error we do not know: Okta's own text on the same screen.
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(passwordRejectedTx(["x.unknown"]));
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({
      step: "create_password",
      error: "password_rejected",
      errorMessage: "x",
    });
  });

  it("correct_email_code_completes_and_returns_account_ready", async () => {
    await setupToCode();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx()) // read: on the email enrolment
      .mockResolvedValueOnce(successTx()); // code accepted

    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "account_ready" });

    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
      verificationCode: "123456",
      exchangeCodeForTokens: false,
    });
    const [[, init]] = calls("/auth/signin/okta/complete");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      state: STATE,
      interactionCode: INTERACTION_CODE,
      codeVerifier: CODE_VERIFIER,
    });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
    expect(client.token.exchangeCodeForTokens).not.toHaveBeenCalled();
    expect(client.tokenManager.setTokens).not.toHaveBeenCalled();

    // The attempt's memory ends with it: an email code step read later shows the same screen.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toMatchObject({ step: "enroll_mfa" });

    // Okta offers an optional authenticator after the code: skipped for the user.
    await idxCancel();
    fetchMock.mockReset();
    await setupToCode();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(optionalPasskeyTx())
      .mockResolvedValueOnce(successTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });
  });

  it("wrong_email_code_keeps_enroll_mfa_with_error", async () => {
    await setupToCode();
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.INVALID_CODE[0])]));

    await expect(idxActivationMfa("000000")).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
      error: "invalid_code",
      attempt: 1,
      maxAttempts: 3,
    });
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();

    // Not on an email code step: nothing is submitted (and nothing skipped).
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(optionalPasskeyTx());
    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // No saved transaction: failed.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "failed" });
  });

  it("expired_email_code_can_be_resent", async () => {
    await setupToCode();
    const expired = () => enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.CODE_EXPIRED[0])]);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce(expired());
    await expect(idxActivationMfa("123456")).resolves.toMatchObject({
      step: "enroll_mfa",
      error: "code_expired",
    });

    client.idx.proceed.mockResolvedValueOnce(expired()).mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationMfaResend()).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
    });
    expect(proceedCalls().at(-1)).toEqual({ resend: true, exchangeCodeForTokens: false });

    // Not on an email code step: the current step, nothing sent.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(optionalPasskeyTx());
    await idxActivationMfaResend();
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // No saved transaction: failed, nothing sent.
    client.idx.proceed.mockReset();
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationMfaResend()).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).not.toHaveBeenCalled();
  });

  it("too_many_wrong_codes_disables_the_invitation", async () => {
    // A lockout on the code: the link is disabled and the customer asks for a new
    // invitation (the expired page). Ended or still pending: both end there and the
    // saved transaction is dropped.
    for (const status of ["TERMINAL", "PENDING"]) {
      await setupToCode();
      client.idx.clearTransactionMeta.mockClear();
      client.idx.proceed
        .mockResolvedValueOnce(enrollEmailTx())
        .mockResolvedValueOnce(lockedTx(status));
      await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "verification_locked" });
      expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
      await idxCancel();
    }
    // Okta ends the attempt without a reason: failed too.
    await setupToCode();
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce({
      status: "TERMINAL",
      neededToProceed: [],
      actions: {},
    } as unknown as IdxTransaction);
    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "failed" });
  });

  it("auto_answers_are_bounded", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValue(emailOnlyChoiceTx());
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({ step: "failed" });
    // The read, the password, then at most three automatic answers.
    expect(client.idx.proceed).toHaveBeenCalledTimes(2 + 3);
  });

  it("password_and_code_are_not_stored_after_submit", async () => {
    const code = "246813";
    const result = await passwordAccepted(NEW_PASSWORD);
    const codeStep = await passkeyAccepted();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce(successTx());
    const done = await idxActivationMfa(code);
    expect(done).toEqual({ step: "account_ready" });

    for (const secret of [NEW_PASSWORD, code]) {
      expect(JSON.stringify([result, codeStep, done])).not.toContain(secret);
      for (const store of [sessionStorage, localStorage]) {
        for (let i = 0; i < store.length; i++) {
          expect(store.getItem(store.key(i)!)).not.toContain(secret);
        }
      }
      // Never sent to the BFF.
      for (const [, init] of fetchMock.mock.calls as [string, RequestInit | undefined][]) {
        expect(String(init?.body ?? "")).not.toContain(secret);
      }
    }
    // Each went to auth-js once, in its own call only.
    const sent = proceedCalls().map((options) => JSON.stringify(options));
    expect(sent.filter((s) => s.includes(NEW_PASSWORD))).toHaveLength(1);
    expect(sent.filter((s) => s.includes(code))).toHaveLength(1);
    // A later call does not resend them.
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(enrollEmailTx());
    await idxActivationMfaResend();
    const later = JSON.stringify(proceedCalls().slice(-2));
    expect(later).not.toContain(NEW_PASSWORD);
    expect(later).not.toContain(code);
  });
});

// ---------------------------------------------------------------------------
// An already-active user (password enrolled) opening the link is never taken
// into the code step; the optional-authenticator skip only follows an
// accepted email code.
// ---------------------------------------------------------------------------

// The user already has a password (and the email): Okta lists both.
const activeContext = {
  user: { type: "object", value: { identifier: INVITEE } },
  authenticatorEnrollments: {
    type: "array",
    value: [
      { key: IDX_AUTHENTICATOR.PASSWORD, id: "lae-synthetic-pw" },
      { key: IDX_AUTHENTICATOR.EMAIL, id: "eae-synthetic" },
    ],
  },
};
const activeSelectTx = () =>
  ({
    status: "PENDING",
    neededToProceed: [selectOf([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.EMAIL])],
    context: activeContext,
    actions: {},
  }) as unknown as IdxTransaction;
const activePasswordChallengeTx = () =>
  ({
    status: "PENDING",
    nextStep: {
      name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
      authenticator: PASSWORD_AUTHENTICATOR,
    },
    neededToProceed: [
      {
        name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        relatesTo: { value: PASSWORD_AUTHENTICATOR },
      },
      selectOf([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.EMAIL]),
    ],
    context: activeContext,
    actions: {},
  }) as unknown as IdxTransaction;

// setupToCode() answers Okta six times: read, password, passkey selected; read, passkey, email.
const SETUP_CALLS = 6;

describe("oktaIdxTransport activation, active users and skips", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("already_active_user_with_password_maps_to_existing_account", async () => {
    for (const first of [activeSelectTx(), activePasswordChallengeTx()]) {
      client.idx.clearTransactionMeta.mockClear();
      startActivationMocks(first);
      await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({
        step: "existing_account",
        maskedEmail: INVITEE_MASKED,
      });
      // Nothing answered for the user: no email chosen, no code sent.
      expect(client.idx.proceed).not.toHaveBeenCalled();
      expect(fetchMock).toHaveBeenCalledTimes(1); // the BFF start only
      expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(2);
      fetchMock.mockReset();

      // A state read of the same transaction: the same screen, nothing sent.
      client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
      client.idx.proceed.mockResolvedValueOnce(first);
      await expect(idxState()).resolves.toMatchObject({ step: "existing_account" });
      expect(proceedCalls()).toEqual([expect.objectContaining({ autoRemediate: false })]);
      client.idx.proceed.mockReset();
      client.idx.getSavedTransactionMeta.mockReset();
    }
  });

  it("skip_not_attempted_on_state_read", async () => {
    await setupToCode();
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(optionalPasskeyTx());

    await expect(idxState()).resolves.toEqual({ step: "failed" });
    expect(proceedCalls().some((options) => options.step === IDX_REMEDIATION.SKIP)).toBe(false);
    expect(client.idx.proceed).toHaveBeenCalledTimes(SETUP_CALLS + 1);
  });

  it("skip_not_attempted_on_wrong_code", async () => {
    await setupToCode();
    // A wrong code: Okta stays on the email enrolment (a skip listed too).
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(withSkip(enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.INVALID_CODE[0])])));
    await expect(idxActivationMfa("000000")).resolves.toMatchObject({
      step: "enroll_mfa",
      error: "invalid_code",
    });

    // Not on the email code step: no code submitted, nothing skipped.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(optionalPasskeyTx());
    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
    expect(proceedCalls().some((options) => options.step === IDX_REMEDIATION.SKIP)).toBe(false);
  });

  it("skip_attempted_after_code_accepted_when_okta_offers_it", async () => {
    await setupToCode();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx()) // read: on the email enrolment
      .mockResolvedValueOnce(optionalPasskeyTx()) // code accepted, optional authenticator offered
      .mockResolvedValueOnce(successTx()); // skipped
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });

    // No skip offered: nothing chosen for the user, failed.
    await idxCancel();
    client.idx.proceed.mockReset();
    await setupToCode();
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce({
      ...optionalPasskeyTx(),
      neededToProceed: [enrollChoiceOf([IDX_AUTHENTICATOR.WEBAUTHN])],
    } as unknown as IdxTransaction);
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "failed" });
    expect(proceedCalls().some((options) => options.step === IDX_REMEDIATION.SKIP)).toBe(false);

    // Okta keeps offering the skip: bounded.
    await idxCancel();
    client.idx.proceed.mockReset();
    await setupToCode();
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValue(optionalPasskeyTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(SETUP_CALLS + 2 + 3);
  });

  // Live reply after the password (2026-11-27): the email is already enrolled and
  // Okta offers only optional authenticators (not the email) with a skip.
  const emailEnrolledOptionalTx = () =>
    withSkip(chooseTx([IDX_AUTHENTICATOR.WEBAUTHN], passwordContext));

  it("an_optional_passkey_is_still_set_up_after_the_password", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx()) // read: on the password enrolment
      .mockResolvedValueOnce(emailEnrolledOptionalTx()) // password saved: optional passkey
      .mockResolvedValueOnce(enrollPasskeyTx([IDX_AUTHENTICATOR.WEBAUTHN])); // selected
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toMatchObject({
      step: "create_passkey",
    });
    expect(proceedCalls().some((o) => o.step === IDX_REMEDIATION.SKIP)).toBe(false);

    // The passkey is saved and Okta asks nothing more (the email is enrolled): the
    // leftover optional step is skipped and the account is ready.
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx([IDX_AUTHENTICATOR.WEBAUTHN]))
      .mockResolvedValueOnce(withSkip(chooseTx([], passwordContext)))
      .mockResolvedValueOnce(successTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });
  });
});

// ---------------------------------------------------------------------------
// Activation, the passkey (step 2): create it in the browser, register it with
// Okta (enroll-authenticator for webauthn), then the emailed code ("yes") or
// the passkey step again with the failure ("no"). Shapes follow auth-js 8.x
// (EnrollAuthenticator with WebauthnEnrollment, inputs clientData /
// attestation / transports). Synthetic values only.
// ---------------------------------------------------------------------------

// The same bytes as OktaAuth.webauthn.getAttestation encodes them (auth-js
// bufferToBase64Url: standard base64), transports as auth-js sends them (the
// JSON text of getTransports()).
const IDX_ATTESTATION = {
  clientData: "AQID+/8=",
  attestation: "+/+/",
  transports: '["internal","hybrid"]',
};

const passkeyRejectedTx = (messages: object[] = [errorOf("synthetic.passkey.rejected")]) =>
  enrollingTx(
    PASSKEY_AUTHENTICATOR,
    messages,
    [IDX_AUTHENTICATOR.WEBAUTHN, IDX_AUTHENTICATOR.EMAIL],
    passwordContext,
  );

// On the passkey screen with a credential: read, then the submit reply.
function passkeySubmitted(reply: IdxTransaction, credential: object = ATTESTATION) {
  client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx()).mockResolvedValueOnce(reply);
  return idxActivationPasskey(credential as Record<string, unknown>);
}

const credentialCalls = () => proceedCalls().filter((options) => "credentials" in options);

describe("oktaIdxTransport activation passkey", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("passkey_step_keeps_the_transaction_and_submits_nothing", async () => {
    await startToPassword();
    await expect(passwordAccepted()).resolves.toEqual({
      step: "create_passkey",
      passkeyOptions: CREATION_OPTIONS,
    });
    // Nothing is submitted for the user, and the transaction stays usable
    // (a cancelled browser prompt retries from here).
    expect(credentialCalls()).toEqual([]);
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(1); // the start only
    for (const options of proceedCalls()) expect(options.exchangeCodeForTokens).toBe(false);
  });

  it("passkey_attestation_is_translated_to_idx_credentials", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    await passkeySubmitted(successTx());

    // clientDataJSON -> clientData, attestationObject -> attestation,
    // transports -> transports. Nothing else (id, rawId, type) is sent.
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false, exchangeCodeForTokens: false }),
      {
        step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
        credentials: IDX_ATTESTATION,
        exchangeCodeForTokens: false,
      },
    ]);

    // No transports from the browser: none sent (as auth-js without getTransports).
    await idxCancel();
    client.idx.proceed.mockReset();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    await passkeySubmitted(successTx(), {
      ...ATTESTATION,
      response: { ...ATTESTATION.response, transports: [] },
    });
    expect(credentialCalls()).toEqual([
      expect.objectContaining({
        credentials: { clientData: IDX_ATTESTATION.clientData, attestation: "+/+/" },
      }),
    ]);

    // A malformed credential never reaches Okta: the passkey failed.
    const malformed: object[] = [
      {},
      { ...ATTESTATION, response: null },
      { ...ATTESTATION, response: { clientDataJSON: "AQID" } },
      { ...ATTESTATION, response: { ...ATTESTATION.response, attestationObject: "" } },
      { ...ATTESTATION, response: { ...ATTESTATION.response, clientDataJSON: 7 } },
      { ...ATTESTATION, response: { ...ATTESTATION.response, attestationObject: "%%%" } },
      { ...ATTESTATION, response: { ...ATTESTATION.response, transports: "internal" } },
      { ...ATTESTATION, response: { ...ATTESTATION.response, transports: [1] } },
    ];
    for (const credential of malformed) {
      await idxCancel();
      client.idx.proceed.mockReset();
      client.idx.proceed.mockResolvedValue(enrollPasskeyTx());
      await expect(idxActivationPasskey(credential as Record<string, unknown>)).resolves.toEqual({
        step: "create_passkey",
        error: "passkey_failed",
      });
      expect(credentialCalls()).toEqual([]);
    }
  });

  it("passkey_accepted_and_okta_done_completes_and_returns_account_ready", async () => {
    // A policy without the email after the passkey: Okta finishes on the submit.
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));

    await expect(passkeySubmitted(successTx())).resolves.toEqual({ step: "account_ready" });

    // Completed through the BFF activation completion path.
    const [[, init]] = calls("/auth/signin/okta/complete");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      state: STATE,
      interactionCode: INTERACTION_CODE,
      codeVerifier: CODE_VERIFIER,
    });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
    expect(client.token.exchangeCodeForTokens).not.toHaveBeenCalled();
    expect(client.tokenManager.setTokens).not.toHaveBeenCalled();

    // Not on the passkey enrolment: nothing is submitted, the current step shows.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({ step: "create_password" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // No saved transaction: failed, nothing sent.
    client.idx.proceed.mockReset();
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).not.toHaveBeenCalled();

    // The BFF failing after Okta accepted the passkey: failed, never a rejection.
    client.idx.canProceed.mockReturnValue(true);
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(passkeySubmitted(successTx())).resolves.toEqual({ step: "failed" });
  });

  it("passkey_rejected_returns_create_passkey_with_passkey_failed", async () => {
    await startToPassword();
    await passwordAccepted();
    client.idx.clearTransactionMeta.mockClear();

    // Okta answers with the passkey enrolment again plus an error (any key): the
    // passkey step with the failure, and fresh options for a retry.
    await expect(passkeySubmitted(passkeyRejectedTx())).resolves.toEqual({
      step: "create_passkey",
      error: "passkey_failed",
      passkeyOptions: CREATION_OPTIONS,
    });
    // The transaction is kept: retry or skip.
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1); // the BFF start only

    // The passkey screen mounting (state read) keeps the failure, whether or not
    // Okta repeats the error.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    for (const read of [passkeyRejectedTx(), enrollPasskeyTx()]) {
      client.idx.proceed.mockResolvedValueOnce(read);
      await expect(idxState()).resolves.toEqual({
        step: "create_passkey",
        error: "passkey_failed",
      });
    }

    // Skipping from there selects the email.
    client.idx.proceed
      .mockResolvedValueOnce(passkeyRejectedTx())
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationSkipPasskey()).resolves.toMatchObject({ step: "enroll_mfa" });
    expect(proceedCalls().at(-1)).toEqual(selectedEnrol(IDX_AUTHENTICATOR.EMAIL));

    // Okta still on the passkey enrolment without an error: not accepted either.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    await expect(passkeySubmitted(enrollPasskeyTx())).resolves.toEqual({
      step: "create_passkey",
      error: "passkey_failed",
      passkeyOptions: CREATION_OPTIONS,
    });

    // auth-js throwing on the submit: the passkey failed, transaction kept.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({
      step: "create_passkey",
      error: "passkey_failed",
    });
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();

    // Rejected with a lockout: the locked screen, start over.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    await expect(
      passkeySubmitted(passkeyRejectedTx([errorOf(IDX_MESSAGE_KEYS.LOCKED[0])])),
    ).resolves.toEqual({ step: "verification_locked" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();

    // Okta ending the attempt on the submit: failed, nothing to resume.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    await expect(
      passkeySubmitted({
        status: "TERMINAL",
        neededToProceed: [],
        actions: {},
      } as unknown as IdxTransaction),
    ).resolves.toEqual({ step: "failed" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("passkey_accepted_then_the_email_code_then_account_ready", async () => {
    await passwordAccepted();
    await expect(passkeyAccepted()).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
    });

    // The right code: Okta offers an optional authenticator with a skip, skipped;
    // account ready.
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(optionalPasskeyTx())
      .mockResolvedValueOnce(successTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });

    // The email offered next to another optional authenticator after the passkey:
    // the email is chosen.
    await idxCancel();
    client.idx.proceed.mockReset();
    await passwordAccepted();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.EMAIL, "phone_number"], passwordContext))
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toMatchObject({
      step: "enroll_mfa",
    });
    expect(proceedCalls().at(-1)).toEqual(selectedEnrol(IDX_AUTHENTICATOR.EMAIL));

    // Okta keeps asking: bounded (the read, the passkey, three answers).
    await idxCancel();
    client.idx.proceed.mockReset();
    await passwordAccepted();
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockResolvedValue(emailOnlyChoiceTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(2 + 3);
  });

  it("passkey_data_is_not_stored_or_logged", async () => {
    const consoleSpies = (["log", "info", "warn", "error", "debug"] as const).map((level) =>
      vi.spyOn(console, level).mockImplementation(() => undefined),
    );
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    const done = await passkeySubmitted(successTx());
    const rejected = await passkeySubmitted(passkeyRejectedTx());
    const malformed = await idxActivationPasskey({ id: ATTESTATION.id });

    const credentialSecrets = [
      ATTESTATION.id,
      ATTESTATION.response.clientDataJSON,
      ATTESTATION.response.attestationObject,
      IDX_ATTESTATION.clientData,
      IDX_ATTESTATION.attestation,
    ];
    // The browser's credential is never handed back (the challenge is, only inside the
    // fresh creation options for a retry).
    for (const secret of credentialSecrets) {
      expect(JSON.stringify([done, rejected, malformed])).not.toContain(secret);
    }
    for (const secret of [...credentialSecrets, ACTIVATION_CHALLENGE]) {
      for (const store of [sessionStorage, localStorage]) {
        for (let i = 0; i < store.length; i++) {
          expect(store.getItem(store.key(i)!)).not.toContain(secret);
        }
      }
      // Never sent to the BFF.
      for (const [, init] of fetchMock.mock.calls as [string, RequestInit | undefined][]) {
        expect(String(init?.body ?? "")).not.toContain(secret);
      }
    }
    // Each credential went to auth-js once, in its own call only.
    expect(credentialCalls()).toHaveLength(2);
    for (const spy of consoleSpies) {
      expect(spy).not.toHaveBeenCalled();
      spy.mockRestore();
    }
  });

  it("passkey_error_reply_on_another_step_does_not_set_passkey_or_request_code", async () => {
    // Okta answers the passkey submit on another step but with an error: the
    // passkey is not saved, and nothing on that list is chosen for the user.
    const errorReply = {
      ...(chooseTx([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.PASSWORD]) as unknown as object),
      messages: [errorOf("synthetic.passkey.error")],
    } as unknown as IdxTransaction;

    await expect(passkeySubmitted(errorReply)).resolves.toEqual({ step: "failed" });

    expect(proceedCalls().filter((options) => options.authenticator)).toEqual([]);
    expect(client.idx.proceed).toHaveBeenCalledTimes(2); // the read and the submit only
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------------------
// Per-attempt state, error replies, failed clears.
// ---------------------------------------------------------------------------

describe("oktaIdxTransport activation, final review", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("password_error_reply_on_another_step_does_not_request_code", async () => {
    // A pending error reply is not "saved", and its list is not answered.
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx()).mockResolvedValueOnce({
      ...(chooseTx([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.WEBAUTHN]) as unknown as object),
      messages: [errorOf("synthetic.password.error")],
    } as unknown as IdxTransaction);

    await expect(idxActivationPassword("Synthetic-Passw0rd!")).resolves.toEqual({
      step: "failed",
    });
    expect(proceedCalls().filter((options) => options.authenticator)).toEqual([]);
    expect(client.idx.proceed).toHaveBeenCalledTimes(2);
  });

  it("identify_resets_activation_choice", async () => {
    // An activation attempt marked the passkey failed...
    await startToPassword();
    await expect(idxActivationPasskey({})).resolves.toEqual({
      step: "create_passkey",
      error: "passkey_failed",
    });

    // ...then the user signs in instead: that attempt's state is dropped.
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed.mockResolvedValueOnce(passwordTx());
    await idxIdentify(EMAIL_ADDRESS);

    // A later activation read starts clean (no carried-over passkey failure).
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxState()).resolves.toEqual({ step: "create_passkey" });
  });

  it("settle_activation_failed_clears_saved_transaction", async () => {
    // Okta answers the link with its list plus an error: failed, and the saved
    // transaction (it holds the activation token) is dropped.
    startActivationMocks({
      ...(chooseTx() as unknown as object),
      messages: [errorOf("synthetic.unexpected.error")],
    } as unknown as IdxTransaction);

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    // Before the start, and again on the failed result.
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(2);
    expect(client.idx.proceed).not.toHaveBeenCalled();

    // An activation state read on a step we do not know: failed, cleared too.
    client.idx.clearTransactionMeta.mockClear();
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(pending("synthetic-unknown-step"));
    await expect(idxState()).resolves.toEqual({ step: "failed" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(1);

    // Okta keeps asking to choose the email: bounded, failed, cleared.
    client.idx.clearTransactionMeta.mockClear();
    startActivationMocks(emailOnlyChoiceTx());
    client.idx.proceed.mockResolvedValue(emailOnlyChoiceTx());
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(2);
  });
});

describe("invited email for the Log In step", () => {
  it("is_remembered_from_the_activation_start_and_forgotten_with_the_attempt", async () => {
    await startToPassword();

    expect(idxActivationEmail()).toBe("invitee@example.com");

    // A failed attempt (no resumable step) forgets it.
    client.idx.proceed.mockReset();
    startActivationMocks(pending("enroll-profile"));
    await idxActivationStart(ACTIVATION_TOKEN);
    expect(idxActivationEmail()).toBeUndefined();
  });

  it("is_unknown_when_okta_names_nobody", async () => {
    await startToPassword({ ...chooseTx(), context: {} } as unknown as IdxTransaction);

    expect(idxActivationEmail()).toBeUndefined();
  });
});

// MPL344-D1: an account reactivated after a deactivate has its factors reset (only the email is
// left). Its next sign-in: the email code, then Okta asks for a sign-in method to be set up, on
// the activation screens (password, then passkey), without an activation token.
describe("oktaIdxTransport set-up during sign-in", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("sign_in_that_okta_turns_into_a_set_up_goes_to_the_activation_screens", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed
      .mockResolvedValueOnce(codeTx()) // identify: only the email is left, code sent
      .mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]))
      .mockResolvedValueOnce(enrollPasswordTx()); // the password chosen for the user

    await expect(idxIdentify(EMAIL_ADDRESS)).resolves.toMatchObject({ step: "code" });
    await expect(idxCode("123456")).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls().at(-1)).toEqual(selectedEnrol(IDX_AUTHENTICATOR.PASSWORD));

    // The activation password screen carries on from the saved sign-in transaction.
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx()) // read the saved transaction
      .mockResolvedValueOnce(enrollPasskeyTx()); // password accepted: the passkey next
    await expect(idxActivationPassword("correct horse battery")).resolves.toMatchObject({
      step: "create_passkey",
    });
  });

  it("set_up_reached_from_sign_in_sends_no_passkey_options", async () => {
    // A sign-in transaction already on the passkey enrolment (after a reload): the screen asks
    // for the options itself; the state never carries them (they hold the user's name).
    client.idx.getSavedTransactionMeta.mockReturnValue({ state: STATE });
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());

    await expect(idxState()).resolves.toEqual({ step: "create_passkey" });
  });

  it("a_reload_during_the_set_up_stays_on_the_set_up", async () => {
    client.idx.getSavedTransactionMeta.mockReturnValue({ state: STATE }); // no activation token
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());

    await expect(idxState()).resolves.toEqual({ step: "create_password" });
  });
});
