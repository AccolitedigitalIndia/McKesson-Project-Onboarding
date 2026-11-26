import type { IdxTransaction } from "@okta/okta-auth-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { IDX_AUTHENTICATOR, IDX_METHOD, IDX_REMEDIATION } from "./idxStepMapper";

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
  },
  token: { exchangeCodeForTokens: vi.fn(), getWithoutPrompt: vi.fn() },
  tokenManager: { setTokens: vi.fn(), add: vi.fn() },
}));
const getOktaAuthClient = vi.hoisted(() => vi.fn(() => client));
vi.mock("../../lib/signin/oktaAuthClient", () => ({ getOktaAuthClient }));

import {
  idxCancel,
  idxCode,
  idxIdentify,
  idxPassword,
  idxResendCode,
  idxState,
} from "./oktaIdxTransport";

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
