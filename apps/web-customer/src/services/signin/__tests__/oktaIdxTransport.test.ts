import { AuthApiError, OAuthError, type IdxTransaction } from "@okta/okta-auth-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
  idxActivationBack,
  idxActivationEmail,
  idxActivationMethod,
  idxActivationMfa,
  idxActivationMfaResend,
  idxActivationPasskey,
  idxActivationPassword,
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
    expect(client.idx.start).toHaveBeenCalledWith(expect.objectContaining({ state: STATE }));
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
      maskedEmail: "a***l@patelophthalmology.com",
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

const activationContext = {
  user: { type: "object", value: { identifier: INVITEE } },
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

// Okta asks to set up a sign-in method: password or passkey.
const chooseTx = (keys: string[] = [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]) =>
  ({
    status: "PENDING",
    neededToProceed: [enrollChoiceOf(keys)],
    context: activationContext,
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

// Enrolling `authenticator`; the method list is still offered next to it.
const enrollingTx = (authenticator: object, messages: object[] = []) => {
  const relatesTo = { type: "object", value: authenticator };
  return {
    status: "PENDING",
    neededToProceed: [
      { name: IDX_REMEDIATION.ENROLL_AUTHENTICATOR, relatesTo },
      enrollChoiceOf([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]),
    ],
    messages,
    context: { ...activationContext, currentAuthenticator: relatesTo },
    actions: {},
  } as unknown as IdxTransaction;
};
const enrollPasswordTx = () =>
  enrollingTx({ key: IDX_AUTHENTICATOR.PASSWORD, id: `aut-${IDX_AUTHENTICATOR.PASSWORD}` });
const enrollPasskeyTx = () =>
  enrollingTx({
    key: IDX_AUTHENTICATOR.WEBAUTHN,
    id: `aut-${IDX_AUTHENTICATOR.WEBAUTHN}`,
    contextualData: { activationData: ACTIVATION_DATA },
  });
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

function startActivationMocks(first: IdxTransaction) {
  fetchMock.mockResolvedValueOnce(json({ step: "idx", state: ACTIVATION_STATE }));
  client.idx.start.mockResolvedValueOnce(first);
}

describe("oktaIdxTransport activation", () => {
  afterEach(() => {
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("activation_token_starts_flow_and_maps_to_choose_method", async () => {
    startActivationMocks(chooseTx());

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "choose_method" });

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
    // The method choice is the user's: nothing is selected for them.
    expect(client.idx.proceed).not.toHaveBeenCalled();
  });

  it("activation_start_calls_bff_before_okta_and_never_requests_tokens", async () => {
    startActivationMocks(chooseTx());

    await idxActivationStart(ACTIVATION_TOKEN);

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

  it("choose_password_returns_create_password", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(chooseTx()) // read the saved transaction
      .mockResolvedValueOnce(enrollPasswordTx()); // password selected

    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false, exchangeCodeForTokens: false }),
      {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: IDX_AUTHENTICATOR.PASSWORD,
        exchangeCodeForTokens: false,
      },
    ]);
    expect(fetchMock).not.toHaveBeenCalled();

    // Already enrolling the password (refresh): shown again, nothing reselected.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "create_password" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Password not offered: failed, nothing selected.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.WEBAUTHN]));
    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // No saved transaction.
    client.idx.canProceed.mockReturnValue(false);
    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "failed" });
  });

  it("choose_passkey_returns_create_passkey_with_options", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(chooseTx()) // read the saved transaction
      .mockResolvedValueOnce(enrollPasskeyTx()); // passkey selected

    const result = await idxActivationMethod("passkey");

    // The creation options createPasskey (src/lib/webauthn.ts) takes, built by
    // OktaAuth.webauthn.buildCredentialCreationOptions and re-encoded base64url.
    expect(result).toEqual({
      step: "create_passkey",
      passkeyOptions: {
        challenge: ACTIVATION_CHALLENGE,
        rp: { name: "Example Org" },
        user: { id: ACTIVATION_USER_ID, name: INVITEE, displayName: "Synthetic Invitee" },
        pubKeyCredParams: ACTIVATION_DATA.pubKeyCredParams,
        attestation: "direct",
        authenticatorSelection: { userVerification: "preferred", requireResidentKey: false },
        excludeCredentials: [{ type: "public-key", id: ENROLLED_CREDENTIAL_ID }],
      },
    });
    expect(proceedCalls()[1]).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      authenticator: IDX_AUTHENTICATOR.WEBAUTHN,
      exchangeCodeForTokens: false,
    });

    // Retry on the create screen (options dropped): read again, not reselected.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationMethod("passkey")).resolves.toMatchObject({
      step: "create_passkey",
      passkeyOptions: { challenge: ACTIVATION_CHALLENGE },
    });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);

    // Okta sent no activation data: failed, not a passkey screen without options.
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(chooseTx())
      .mockResolvedValueOnce(enrollingTx({ key: IDX_AUTHENTICATOR.WEBAUTHN, id: "aut-x" }));
    await expect(idxActivationMethod("passkey")).resolves.toEqual({ step: "failed" });
  });

  it("back_with_passkey_unavailable_marks_passkey_failed", async () => {
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);

    // On the passkey screen, the browser cannot create one: back to the choice.
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationBack(true)).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });
    // "Back" is ours, not an Okta step: nothing is submitted to Okta.
    expect(proceedCalls()).toEqual([expect.objectContaining({ autoRemediate: false })]);

    // A state read (the choice screen mounting, or a reload in this tab) stays
    // on the choice with the passkey still marked unavailable.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxState()).resolves.toEqual({ step: "choose_method", error: "passkey_failed" });

    // Choosing the password from there selects it.
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      authenticator: IDX_AUTHENTICATOR.PASSWORD,
      exchangeCodeForTokens: false,
    });

    // "Choose a different method" later in the same attempt: the earlier
    // passkey failure still stands.
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationBack(false)).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });

    // A new link starts clean: back without a failure has no error.
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationBack(false)).resolves.toEqual({ step: "choose_method" });

    // Nothing to go back to (no method list offered): failed.
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationBack(false)).resolves.toEqual({ step: "failed" });
  });

  it("email_code_before_choice_maps_to_enroll_mfa_then_choose_method", async () => {
    // Okta first asks to enrol the email (the only choice), then sends a code.
    startActivationMocks(emailOnlyChoiceTx());
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
    expect(proceedCalls()).toEqual([
      {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
        exchangeCodeForTokens: false,
      },
    ]);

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

    // Right code: the method choice.
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce(chooseTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "choose_method" });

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
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "choose_method" });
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
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);

    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxState()).resolves.toEqual({ step: "choose_method" });
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    // No passkey options on a state read (they hold the user's name).
    await expect(idxState()).resolves.toEqual({ step: "create_passkey" });
    expect(proceedCalls().every((o) => o.autoRemediate === false)).toBe(true);

    // A sign-in transaction is read as before (an enrolment there fails closed).
    client.idx.getSavedTransactionMeta.mockReturnValue({ state: STATE });
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxState()).resolves.toEqual({ step: "failed" });
  });

  it("activation_is_detected_before_the_saved_transaction_is_read", async () => {
    // auth-js may clear its saved meta while reading (terminal success or
    // cancel): the activation check uses the meta as it was before the read.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockImplementationOnce(() => {
      // The read itself drops the saved meta.
      client.idx.getSavedTransactionMeta.mockReturnValue(undefined);
      return Promise.resolve(chooseTx());
    });

    await expect(idxState()).resolves.toEqual({ step: "choose_method" });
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
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxActivationMfaResend()).resolves.toEqual({ step: "choose_method" });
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
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await idxActivationBack(true);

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
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxActivationBack(false)).resolves.toEqual({ step: "choose_method" });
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

  it("server_error_on_activation_start_still_maps_to_failed", async () => {
    const rejections: unknown[] = [
      new AuthApiError({ errorSummary: "Unknown error" }, { status: 500 } as never),
      new OAuthError("server_error", "synthetic", { status: 503 } as never),
      new OAuthError("too_many_requests", "synthetic", { status: 429 } as never),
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
// Activation, password path: the password, then the emailed 6-digit code as
// MFA. Shapes follow auth-js 8.x (EnrollAuthenticator with OktaPassword /
// VerificationCodeAuthenticator, SelectAuthenticatorEnroll, Skip). Synthetic
// values only.
// ---------------------------------------------------------------------------

const NEW_PASSWORD = "Synthetic-Passw0rd!";
const INVITEE_MASKED = "i••••••@example.com";

const passwordRejectedTx = (keys: string[]) =>
  enrollingTx(
    { key: IDX_AUTHENTICATOR.PASSWORD, id: `aut-${IDX_AUTHENTICATOR.PASSWORD}` },
    keys.map(errorOf),
  );
// After the email, Okta offers an optional passkey with a skip.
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

// On the password screen: submits the password, Okta asks for the email next.
async function passwordAccepted(password = NEW_PASSWORD) {
  client.idx.proceed
    .mockResolvedValueOnce(enrollPasswordTx()) // read: on the password enrolment
    .mockResolvedValueOnce(emailOnlyChoiceTx()) // password saved, enrol the email
    .mockResolvedValueOnce(enrollEmailTx()); // email selected, code sent
  return idxActivationPassword(password);
}

describe("oktaIdxTransport activation password path", () => {
  afterEach(async () => {
    // Drop the in-memory activation state so it cannot leak into another test.
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("password_accepted_moves_to_enroll_mfa", async () => {
    await expect(passwordAccepted()).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
    });
    expect(proceedCalls()).toEqual([
      expect.objectContaining({ autoRemediate: false, exchangeCodeForTokens: false }),
      {
        step: IDX_REMEDIATION.ENROLL_AUTHENTICATOR,
        password: NEW_PASSWORD,
        exchangeCodeForTokens: false,
      },
      {
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        authenticator: IDX_AUTHENTICATOR.EMAIL,
        exchangeCodeForTokens: false,
      },
    ]);
    // The password goes to auth-js only.
    expect(fetchMock).not.toHaveBeenCalled();

    // The second-step screen mounting (state read) stays on it.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toEqual({ step: "enroll_mfa", maskedEmail: INVITEE_MASKED });

    // Email offered next to an optional passkey after the password: the email
    // is enrolled, the user is not sent back to the method choice.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.WEBAUTHN]))
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toMatchObject({
      step: "enroll_mfa",
    });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      authenticator: IDX_AUTHENTICATOR.EMAIL,
      exchangeCodeForTokens: false,
    });

    // Email already enrolled: Okta challenges it (choose it, confirm the email
    // method, code sent). Answered for the user, same screen.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(selectEmailTx())
      .mockResolvedValueOnce(verificationDataTx())
      .mockResolvedValueOnce(codeTx());
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: "a••••••@patelophthalmology.com",
    });
    expect(proceedCalls().slice(2)).toEqual([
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

    // Not on the password enrolment: nothing is submitted, the current step shows.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({ step: "choose_method" });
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
    // password then goes through.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxState()).resolves.toEqual({ step: "create_password" });
    await expect(passwordAccepted()).resolves.toMatchObject({ step: "enroll_mfa" });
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
    await passwordAccepted();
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

    // The second-step memory ends with the attempt: an email code step read
    // later is the invitation's "verify your email" again.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toMatchObject({ step: "enroll_mfa" });

    // Okta offers an optional passkey after the email: skipped for the user.
    await idxCancel();
    fetchMock.mockReset();
    await passwordAccepted();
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
    await passwordAccepted();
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
    await passwordAccepted();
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

  it("too_many_wrong_codes_in_the_second_step_disables_the_invitation", async () => {
    // A lockout in the second step is the same as in the first code: the link is
    // disabled and the customer asks for a new invitation (the expired page).
    // Ended or still pending: both end there and the saved transaction is dropped.
    for (const status of ["TERMINAL", "PENDING"]) {
      await passwordAccepted();
      client.idx.clearTransactionMeta.mockClear();
      client.idx.proceed
        .mockResolvedValueOnce(enrollEmailTx())
        .mockResolvedValueOnce(lockedTx(status));
      await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "verification_locked" });
      expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
      await idxCancel();
    }
    // Okta ends the attempt without a reason: failed too.
    await passwordAccepted();
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce({
      status: "TERMINAL",
      neededToProceed: [],
      actions: {},
    } as unknown as IdxTransaction);
    await expect(idxActivationMfa("000000")).resolves.toEqual({ step: "failed" });
  });

  it("second_step_auto_answers_are_bounded", async () => {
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
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce(successTx());
    const done = await idxActivationMfa(code);
    expect(done).toEqual({ step: "account_ready" });

    for (const secret of [NEW_PASSWORD, code]) {
      expect(JSON.stringify([result, done])).not.toContain(secret);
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
// Fix round 1: an already-active user (password enrolled) opening the link is
// never taken into the second step; the optional-authenticator skip only
// follows an accepted email code.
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

describe("oktaIdxTransport activation password path, fix round 1", () => {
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
    await passwordAccepted();
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(optionalPasskeyTx());

    await expect(idxState()).resolves.toEqual({ step: "failed" });
    expect(proceedCalls().some((options) => options.step === IDX_REMEDIATION.SKIP)).toBe(false);
    expect(client.idx.proceed).toHaveBeenCalledTimes(3 + 1);
  });

  it("skip_not_attempted_on_wrong_code", async () => {
    await passwordAccepted();
    // A wrong code: Okta stays on the email enrolment (a skip listed too).
    const wrong = {
      ...enrollEmailTx([errorOf(IDX_MESSAGE_KEYS.INVALID_CODE[0])]),
    } as unknown as { neededToProceed: object[] };
    wrong.neededToProceed = [...wrong.neededToProceed, { name: IDX_REMEDIATION.SKIP }];
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce(wrong as unknown as IdxTransaction);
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
    await passwordAccepted();
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx()) // read: on the email enrolment
      .mockResolvedValueOnce(optionalPasskeyTx()) // code accepted, optional passkey offered
      .mockResolvedValueOnce(successTx()); // skipped
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });

    // No skip offered: nothing chosen for the user, failed.
    await idxCancel();
    client.idx.proceed.mockReset();
    await passwordAccepted();
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx()).mockResolvedValueOnce({
      ...optionalPasskeyTx(),
      neededToProceed: [enrollChoiceOf([IDX_AUTHENTICATOR.WEBAUTHN])],
    } as unknown as IdxTransaction);
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "failed" });
    expect(proceedCalls().some((options) => options.step === IDX_REMEDIATION.SKIP)).toBe(false);

    // Okta keeps offering the skip: bounded.
    await idxCancel();
    client.idx.proceed.mockReset();
    await passwordAccepted();
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValue(optionalPasskeyTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(3 + 2 + 3);
  });
});

// Live reply after the password (2026-11-27): the email is already enrolled, Okta
// offers only optional authenticators (not the email) with a skip. Nothing asks
// for an emailed code; the optional step is skipped and the account is ready.
describe("oktaIdxTransport activation password path, email already enrolled", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
    client.idx.proceed.mockReset();
  });

  const emailEnrolledOptionalTx = () =>
    ({
      status: "PENDING",
      neededToProceed: [
        enrollChoiceOf([IDX_AUTHENTICATOR.WEBAUTHN]),
        { name: IDX_REMEDIATION.SKIP },
      ],
      context: {
        user: { type: "object", value: { identifier: INVITEE } },
        authenticatorEnrollments: {
          type: "array",
          value: [
            { key: IDX_AUTHENTICATOR.EMAIL, id: "eae-synthetic" },
            { key: IDX_AUTHENTICATOR.PASSWORD, id: "lae-synthetic-pw" },
          ],
        },
      },
      actions: {},
    }) as unknown as IdxTransaction;

  it("email_enrolled_and_only_optional_offered_skips_to_account_ready", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx()) // read: on the password enrolment
      .mockResolvedValueOnce(emailOnlyChoiceTx()) // password saved, email chosen for the user
      .mockResolvedValueOnce(emailEnrolledOptionalTx()) // email already enrolled: optional only
      .mockResolvedValueOnce(successTx()); // skipped
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });
  });

  it("email_enrolled_without_a_skip_still_fails_closed", async () => {
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasswordTx())
      .mockResolvedValueOnce(emailOnlyChoiceTx())
      .mockResolvedValueOnce({
        ...emailEnrolledOptionalTx(),
        neededToProceed: [enrollChoiceOf([IDX_AUTHENTICATOR.WEBAUTHN])],
      } as unknown as IdxTransaction);
    await expect(idxActivationPassword(NEW_PASSWORD)).resolves.toEqual({ step: "failed" });
    expect(proceedCalls().some((o) => o.step === IDX_REMEDIATION.SKIP)).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// Activation, passkey path: create the passkey in the browser, register it
// with Okta (enroll-authenticator for webauthn), then account ready ("yes")
// or back to the choice with the passkey marked unavailable ("no"). Shapes
// follow auth-js 8.x (EnrollAuthenticator with WebauthnEnrollment, inputs
// clientData / attestation / transports). Synthetic values only.
// ---------------------------------------------------------------------------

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
    {
      key: IDX_AUTHENTICATOR.WEBAUTHN,
      id: `aut-${IDX_AUTHENTICATOR.WEBAUTHN}`,
      contextualData: { activationData: ACTIVATION_DATA },
    },
    messages,
  );

// On the create-passkey screen with a credential: read, then the submit reply.
function passkeySubmitted(reply: IdxTransaction, credential: object = ATTESTATION) {
  client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx()).mockResolvedValueOnce(reply);
  return idxActivationPasskey(credential as Record<string, unknown>);
}

const credentialCalls = () => proceedCalls().filter((options) => "credentials" in options);

describe("oktaIdxTransport activation passkey path", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("passkey_options_built_from_activation_data", async () => {
    startActivationMocks(chooseTx());
    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "choose_method" });
    client.idx.proceed.mockResolvedValueOnce(chooseTx()).mockResolvedValueOnce(enrollPasskeyTx());

    const result = await idxActivationMethod("passkey");

    // Okta's activation data, through OktaAuth.webauthn.buildCredentialCreationOptions,
    // in the base64url JSON createPasskey takes; the enrolled passkey is excluded.
    expect(result).toEqual({
      step: "create_passkey",
      passkeyOptions: {
        challenge: ACTIVATION_CHALLENGE,
        rp: ACTIVATION_DATA.rp,
        user: ACTIVATION_DATA.user,
        pubKeyCredParams: ACTIVATION_DATA.pubKeyCredParams,
        attestation: ACTIVATION_DATA.attestation,
        authenticatorSelection: ACTIVATION_DATA.authenticatorSelection,
        excludeCredentials: [{ type: "public-key", id: ENROLLED_CREDENTIAL_ID }],
      },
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
        step: "choose_method",
        error: "passkey_failed",
      });
      expect(credentialCalls()).toEqual([]);
    }
  });

  it("valid_passkey_completes_and_returns_account_ready", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));

    await expect(passkeySubmitted(successTx())).resolves.toEqual({ step: "account_ready" });

    // Completed through the BFF activation completion path (Task 1).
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

    // The attempt's memory ended with it: an email code step read later is the
    // invitation's "verify your email", not the second step.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toMatchObject({ step: "enroll_mfa" });

    // Not on the passkey enrolment: nothing is submitted, the current step shows.
    client.idx.proceed.mockReset();
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({ step: "choose_method" });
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

  it("passkey_rejected_returns_choose_method_with_passkey_failed", async () => {
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);
    client.idx.clearTransactionMeta.mockClear();

    // Okta answers with the passkey enrolment again plus an error (any key).
    await expect(passkeySubmitted(passkeyRejectedTx())).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });
    // The transaction is kept: the password path still works.
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1); // the BFF start only

    // The choice screen mounting (state read) keeps the passkey unavailable,
    // whether or not Okta repeats the error.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    for (const read of [passkeyRejectedTx(), enrollPasskeyTx()]) {
      client.idx.proceed.mockResolvedValueOnce(read);
      await expect(idxState()).resolves.toEqual({ step: "choose_method", error: "passkey_failed" });
    }

    // Choosing the password from there selects it.
    client.idx.proceed
      .mockResolvedValueOnce(passkeyRejectedTx())
      .mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      authenticator: IDX_AUTHENTICATOR.PASSWORD,
      exchangeCodeForTokens: false,
    });

    // Okta still on the passkey enrolment without an error: not accepted either.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    await expect(passkeySubmitted(enrollPasskeyTx())).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });

    // auth-js throwing on the submit: the passkey failed, transaction kept.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockRejectedValueOnce(new Error("AuthApiError"));
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();

    // Rejected with no method list left to go back to: fail closed, start over.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.clearTransactionMeta.mockClear();
    const rejected = passkeyRejectedTx() as unknown as { neededToProceed: object[] };
    const noChoice = {
      ...rejected,
      neededToProceed: rejected.neededToProceed.slice(0, 1),
    } as unknown as IdxTransaction;
    await expect(passkeySubmitted(noChoice)).resolves.toEqual({ step: "failed" });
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

  it("passkey_activation_continues_to_enroll_mfa_when_okta_requires_email", async () => {
    // Passkey accepted; Okta asks to enrol the (required) email: chosen for
    // the user, code sent, the second-step screen.
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx()) // read: on the passkey enrolment
      .mockResolvedValueOnce(emailOnlyChoiceTx()) // passkey saved, enrol the email
      .mockResolvedValueOnce(enrollEmailTx()); // email selected, code sent
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toEqual({
      step: "enroll_mfa",
      maskedEmail: INVITEE_MASKED,
    });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      authenticator: IDX_AUTHENTICATOR.EMAIL,
      exchangeCodeForTokens: false,
    });

    // The second-step screen mounting (state read) stays on it.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toEqual({ step: "enroll_mfa", maskedEmail: INVITEE_MASKED });

    // The right code: Okta offers the optional password with a skip, skipped;
    // account ready.
    fetchMock.mockResolvedValueOnce(json({ step: "account_ready" }));
    client.idx.proceed
      .mockResolvedValueOnce(enrollEmailTx())
      .mockResolvedValueOnce({
        status: "PENDING",
        neededToProceed: [
          enrollChoiceOf([IDX_AUTHENTICATOR.PASSWORD]),
          { name: IDX_REMEDIATION.SKIP },
        ],
        context: activationContext,
        actions: {},
      } as unknown as IdxTransaction)
      .mockResolvedValueOnce(successTx());
    await expect(idxActivationMfa("123456")).resolves.toEqual({ step: "account_ready" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SKIP,
      exchangeCodeForTokens: false,
    });

    // Email offered next to the optional password after the passkey: the email
    // is enrolled, the user is not sent back to the method choice.
    await idxCancel();
    client.idx.proceed.mockReset();
    client.idx.proceed
      .mockResolvedValueOnce(enrollPasskeyTx())
      .mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.PASSWORD]))
      .mockResolvedValueOnce(enrollEmailTx());
    await expect(idxActivationPasskey(ATTESTATION)).resolves.toMatchObject({
      step: "enroll_mfa",
    });

    // Okta keeps asking: bounded (the read, the passkey, three answers).
    await idxCancel();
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

    const secrets = [
      ATTESTATION.id,
      ATTESTATION.response.clientDataJSON,
      ATTESTATION.response.attestationObject,
      IDX_ATTESTATION.clientData,
      IDX_ATTESTATION.attestation,
      ACTIVATION_CHALLENGE,
    ];
    for (const secret of secrets) {
      expect(JSON.stringify([done, rejected, malformed])).not.toContain(secret);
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
    // passkey is not saved, so the email is not chosen for a second step.
    const errorReply = {
      ...(chooseTx([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.PASSWORD]) as unknown as object),
      messages: [errorOf("synthetic.passkey.error")],
    } as unknown as IdxTransaction;

    await expect(passkeySubmitted(errorReply)).resolves.toEqual({ step: "failed" });

    expect(proceedCalls().filter((options) => options.authenticator)).toEqual([]);
    expect(client.idx.proceed).toHaveBeenCalledTimes(2); // the read and the submit only
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();

    // An email code step read afterwards is the invitation's, not a second step.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());
    await expect(idxState()).resolves.toMatchObject({ step: "enroll_mfa" });
  });
});

// ---------------------------------------------------------------------------
// Final review fixes: per-attempt state, passkey not offered, failed clears.
// ---------------------------------------------------------------------------

describe("oktaIdxTransport activation, final review", () => {
  afterEach(async () => {
    await idxCancel();
    client.idx.getSavedTransactionMeta.mockReset();
  });

  it("passkey_not_offered_returns_choose_method_with_passkey_failed", async () => {
    // The policy offers only the password: choosing the passkey goes back to
    // the choice with the passkey unavailable, nothing selected or cleared.
    client.idx.proceed.mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.PASSWORD]));

    await expect(idxActivationMethod("passkey")).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
    expect(client.idx.clearTransactionMeta).not.toHaveBeenCalled();

    // The choice screen mounting keeps the passkey unavailable.
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.PASSWORD]));
    await expect(idxState()).resolves.toEqual({ step: "choose_method", error: "passkey_failed" });

    // The password path still works.
    client.idx.proceed
      .mockResolvedValueOnce(chooseTx([IDX_AUTHENTICATOR.PASSWORD]))
      .mockResolvedValueOnce(enrollPasswordTx());
    await expect(idxActivationMethod("password")).resolves.toEqual({ step: "create_password" });
    expect(proceedCalls().at(-1)).toEqual({
      step: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      authenticator: IDX_AUTHENTICATOR.PASSWORD,
      exchangeCodeForTokens: false,
    });
  });

  it("password_error_reply_on_another_step_does_not_request_code", async () => {
    // Same rule on the password path: a pending error reply is not "saved".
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

  it("passkey_not_offered_without_a_method_list_still_fails_closed", async () => {
    // No method list at all (an unexpected state): failed, nothing selected.
    client.idx.proceed.mockResolvedValueOnce(enrollEmailTx());

    await expect(idxActivationMethod("passkey")).resolves.toEqual({ step: "failed" });
    expect(client.idx.proceed).toHaveBeenCalledTimes(1);
  });

  it("identify_resets_activation_choice", async () => {
    // An activation attempt marked the passkey unavailable...
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);
    client.idx.proceed.mockResolvedValueOnce(enrollPasskeyTx());
    await expect(idxActivationBack(true)).resolves.toEqual({
      step: "choose_method",
      error: "passkey_failed",
    });

    // ...then the user signs in instead: that attempt's state is dropped.
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyTx());
    client.idx.proceed.mockResolvedValueOnce(passwordTx());
    await idxIdentify(EMAIL_ADDRESS);

    // A later activation read starts clean (no carried-over passkey failure).
    client.idx.getSavedTransactionMeta.mockReturnValue(ACTIVATION_META);
    client.idx.proceed.mockResolvedValueOnce(chooseTx());
    await expect(idxState()).resolves.toEqual({ step: "choose_method" });
  });

  it("settle_activation_failed_clears_saved_transaction", async () => {
    // Okta answers the link with the method list plus an error: failed, and
    // the saved transaction (it holds the activation token) is dropped.
    startActivationMocks({
      ...(chooseTx() as unknown as object),
      messages: [errorOf("synthetic.unexpected.error")],
    } as unknown as IdxTransaction);

    await expect(idxActivationStart(ACTIVATION_TOKEN)).resolves.toEqual({ step: "failed" });
    // Before the start, and again on the failed result.
    expect(client.idx.clearTransactionMeta).toHaveBeenCalledTimes(2);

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
    startActivationMocks(chooseTx());
    await idxActivationStart(ACTIVATION_TOKEN);

    expect(idxActivationEmail()).toBe("invitee@example.com");

    // A failed attempt (no resumable step) forgets it.
    client.idx.proceed.mockReset();
    startActivationMocks(pending("enroll-profile"));
    await idxActivationStart(ACTIVATION_TOKEN);
    expect(idxActivationEmail()).toBeUndefined();
  });

  it("is_unknown_when_okta_names_nobody", async () => {
    startActivationMocks({ ...chooseTx(), context: {} } as unknown as IdxTransaction);
    await idxActivationStart(ACTIVATION_TOKEN);

    expect(idxActivationEmail()).toBeUndefined();
  });
});
