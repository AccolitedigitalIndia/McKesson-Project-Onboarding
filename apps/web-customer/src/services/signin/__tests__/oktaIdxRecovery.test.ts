import type { IdxTransaction } from "@okta/okta-auth-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../onboardingApi";
import { IDX_AUTHENTICATOR, IDX_MESSAGE_KEYS, IDX_REMEDIATION } from "../idxStepMapper";

// auth-js is replaced by a fake client; fetch is stubbed. Nothing reaches Okta or the BFF.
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
  token: { exchangeCodeForTokens: vi.fn() },
}));
const getOktaAuthClient = vi.hoisted(() => vi.fn(() => client));
vi.mock("../../../lib/signin/oktaAuthClient", () => ({ getOktaAuthClient }));

import {
  idxActivationStart,
  idxIdentify,
  idxRecoveryCode,
  idxRecoveryPassword,
  idxRecoveryResend,
  idxRecoveryStart,
} from "../oktaIdxTransport";

const EMAIL = "amit.patel@patelophthalmology.com";
const STATE = "recovery-state-1";

function pending(name: string, authenticatorKey?: string, extra: object = {}): IdxTransaction {
  return {
    status: "PENDING",
    nextStep: { name, ...(authenticatorKey && { authenticator: { key: authenticatorKey } }) },
    neededToProceed: [{ name }],
    context: { user: { type: "object", value: { identifier: EMAIL } } },
    actions: {},
    ...extra,
  } as unknown as IdxTransaction;
}

const identifyRecoveryTx = () => pending("identify-recovery");
const emailCodeTx = (extra: object = {}) =>
  pending(IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, IDX_AUTHENTICATOR.EMAIL, extra);
const resetTx = (extra: object = {}) => pending("reset-authenticator", undefined, extra);
const successTx = () =>
  ({
    status: "SUCCESS",
    interactionCode: "never-redeemed",
    meta: { state: STATE, codeVerifier: "v".repeat(43) },
    neededToProceed: [],
    actions: {},
  }) as unknown as IdxTransaction;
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

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const calls = (path: string) =>
  (fetchMock.mock.calls as [string, RequestInit][]).filter(([url]) => url === path);

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  client.idx.canProceed.mockReturnValue(true);
  client.idx.getSavedTransactionMeta.mockReturnValue({ state: STATE });
});

afterEach(() => {
  vi.clearAllMocks();
  client.idx.proceed.mockReset();
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

describe("okta_js password recovery transport", () => {
  it("a_422_on_start_for_a_reserved_domain_is_an_api_422_not_failed", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "validation error" }, 422));

    await expect(idxRecoveryStart("someone@example.invalid")).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
    });
  });

  it("a_503_on_start_is_the_failed_step_never_not_found", async () => {
    // The BFF answers 503 when it could not check the account (a database outage): the customer
    // must see the try-again failure, not the "we couldn't find your account" screen.
    fetchMock.mockResolvedValueOnce(json({ detail: "The account could not be checked" }, 503));

    const result = await idxRecoveryStart(EMAIL);

    expect(result).toEqual(expect.objectContaining({ step: "failed" }));
    expect(result.step).not.toBe("not_found");
    expect(client.idx.start).not.toHaveBeenCalled(); // no Okta attempt was opened
  });

  it("a_422_after_the_start_is_failed_not_an_invalid_email", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockRejectedValueOnce(new ApiError(422));

    expect(await idxRecoveryStart("a@clinic.example")).toEqual(
      expect.objectContaining({ step: "failed" }),
    );
  });

  it("start_opens_the_bff_attempt_then_runs_okta_recovery_and_returns_reset_sent", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(identifyRecoveryTx());
    client.idx.proceed
      .mockResolvedValueOnce(selectEmailTx()) // identify-recovery answered
      .mockResolvedValueOnce(emailCodeTx()); // email authenticator chosen

    const result = await idxRecoveryStart(EMAIL);

    expect(calls("/auth/recovery/okta/start")).toHaveLength(1);
    expect(client.idx.start).toHaveBeenCalledWith(
      expect.objectContaining({ flow: "recoverPassword", state: STATE }),
    );
    // max_age is for sign-in only (D14): a recovery starts without it.
    expect(client.idx.start).toHaveBeenCalledWith(
      expect.not.objectContaining({ maxAge: expect.anything() }),
    );
    expect(result.step).toBe("reset_sent");
  });

  it("start_follows_oktas_real_recovery_shape_identify_then_the_recover_action", async () => {
    // Live run (2026-12-02): the recovery flow opens on `identify`, and after the address Okta
    // asks for the CURRENT password with a `currentAuthenticatorEnrollment-recover` action.
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(pending(IDX_REMEDIATION.IDENTIFY));
    const recover = vi.fn(); // present on the challenge: its presence is what is checked
    const verificationTx = () =>
      pending(IDX_REMEDIATION.VERIFICATION_DATA, undefined, {
        neededToProceed: [
          {
            name: IDX_REMEDIATION.VERIFICATION_DATA,
            relatesTo: { value: { key: IDX_AUTHENTICATOR.EMAIL } },
            value: [
              {
                name: "authenticator",
                form: { value: [{ name: "methodType", options: [{ value: "email" }] }] },
              },
            ],
          },
        ],
      });
    client.idx.proceed
      .mockResolvedValueOnce(
        pending(IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, IDX_AUTHENTICATOR.PASSWORD, {
          actions: { "currentAuthenticatorEnrollment-recover": recover },
        }),
      ) // identify answered: Okta asks for the password
      .mockResolvedValueOnce(verificationTx()) // the recover action taken through proceed
      .mockResolvedValueOnce(emailCodeTx()); // email method confirmed, the code is sent

    const result = await idxRecoveryStart(EMAIL);

    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ step: IDX_REMEDIATION.IDENTIFY, username: EMAIL }),
    );
    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ actions: ["currentAuthenticatorEnrollment-recover"] }),
    );
    expect(recover).not.toHaveBeenCalled(); // never called directly: it would leave the saved one behind
    expect(result.step).toBe("reset_sent");
  });

  it("start_picks_password_when_okta_offers_passkeys_or_password_after_the_address", async () => {
    // Live run (2026-12-05, org with passkeys): after the address Okta answers with
    // select-authenticator-authenticate offering only Passkeys and Password (no email). Password
    // leads to the current-password challenge, which carries the "forgot it" action.
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(pending(IDX_REMEDIATION.IDENTIFY));
    const selectPasskeyOrPasswordTx = () =>
      pending(IDX_REMEDIATION.SELECT_AUTHENTICATOR, undefined, {
        neededToProceed: [
          {
            name: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
            value: [
              {
                name: "authenticator",
                options: [
                  { label: "Passkeys", value: {}, relatesTo: { key: IDX_AUTHENTICATOR.WEBAUTHN } },
                  { label: "Password", value: {}, relatesTo: { key: IDX_AUTHENTICATOR.PASSWORD } },
                ],
              },
            ],
          },
        ],
      });
    client.idx.proceed
      .mockResolvedValueOnce(selectPasskeyOrPasswordTx()) // identify answered
      .mockResolvedValueOnce(
        pending(IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, IDX_AUTHENTICATOR.PASSWORD, {
          actions: { "currentAuthenticatorEnrollment-recover": vi.fn() },
        }),
      ) // password chosen
      .mockResolvedValueOnce(emailCodeTx()); // the recover action: Okta sends the code

    const result = await idxRecoveryStart(EMAIL);

    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        step: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
        authenticator: IDX_AUTHENTICATOR.PASSWORD,
      }),
    );
    expect(client.idx.proceed).toHaveBeenNthCalledWith(
      3,
      expect.objectContaining({ actions: ["currentAuthenticatorEnrollment-recover"] }),
    );
    expect(result.step).toBe("reset_sent");
  });

  it("start_hands_a_staff_address_to_the_staff_app_without_calling_okta", async () => {
    fetchMock.mockResolvedValueOnce(
      json({ step: "staff", redirectTo: "https://staff.example.com/login?login_hint=x" }),
    );

    const result = await idxRecoveryStart("someone@mckesson.com");

    expect(result).toEqual({
      step: "staff",
      redirectTo: "https://staff.example.com/login?login_hint=x",
    });
    expect(client.idx.start).not.toHaveBeenCalled();
  });

  it("a_wrong_code_stays_on_reset_sent_with_invalid_code", async () => {
    client.idx.proceed.mockResolvedValueOnce(
      emailCodeTx({
        messages: [{ class: "ERROR", i18n: { key: IDX_MESSAGE_KEYS.INVALID_CODE[0] } }],
      }),
    );

    const result = await idxRecoveryCode("123456");

    expect(result).toMatchObject({ step: "reset_sent", error: "invalid_code" });
  });

  it("a_correct_code_goes_to_set_new_password", async () => {
    client.idx.proceed.mockResolvedValueOnce(resetTx());

    expect((await idxRecoveryCode("123456")).step).toBe("set_new_password");
  });

  // Live run (2026-12-03): the sixth wrong code in a reset gets HTTP 429, key oie.tooManyRequests.
  // The screens show "Too many attempts" for an ApiError 429, so both ways auth-js can surface
  // it (an answer carrying the key, or a thrown error with the status) become that.
  it("okta_too_many_requests_in_an_answer_becomes_an_api_429", async () => {
    client.idx.proceed.mockResolvedValueOnce({
      status: "PENDING",
      neededToProceed: [{ name: "challenge-authenticator" }],
      messages: [{ class: "ERROR", i18n: { key: "oie.tooManyRequests" } }],
      actions: {},
    } as unknown as IdxTransaction);

    await expect(idxRecoveryCode("123456")).rejects.toMatchObject({
      name: "ApiError",
      status: 429,
    });
  });

  it.each([{ status: 429 }, { xhr: { status: 429 } }, { resp: { status: 429 } }])(
    "a_thrown_auth_js_429_%o_becomes_an_api_429",
    async (shape) => {
      client.idx.proceed.mockRejectedValueOnce(
        Object.assign(new Error("Too many requests"), shape),
      );

      await expect(idxRecoveryCode("123456")).rejects.toMatchObject({
        name: "ApiError",
        status: 429,
      });
    },
  );

  it("a_429_when_okta_opens_the_reset_becomes_an_api_429", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockRejectedValueOnce(
      Object.assign(new Error("Too many requests"), { status: 429 }),
    );

    await expect(idxRecoveryStart(EMAIL)).rejects.toMatchObject({ name: "ApiError", status: 429 });
  });

  it("a_thrown_error_without_429_still_resolves_to_failed", async () => {
    client.idx.proceed.mockRejectedValueOnce(Object.assign(new Error("boom"), { status: 500 }));

    await expect(idxRecoveryCode("123456")).resolves.toEqual({ step: "failed" });
  });

  // Live run (2026-12-03): after a few minutes Okta answers HTTP 401, key idx.session.expired
  // ("The session has expired."), with no remediation. The reset is over: start again.
  describe("an_expired_reset_session", () => {
    const sessionExpiredTx = (status: string) =>
      ({
        status,
        neededToProceed: [],
        messages: [{ class: "ERROR", i18n: { key: IDX_MESSAGE_KEYS.SESSION_EXPIRED[0] } }],
        actions: {},
      }) as unknown as IdxTransaction;

    it.each(["TERMINAL", "PENDING", "FAILURE"])(
      "on_the_code_step_with_status_%s_maps_to_reset_expired_and_ends_the_flow",
      async (status) => {
        client.idx.proceed.mockResolvedValueOnce(sessionExpiredTx(status));

        await expect(idxRecoveryCode("123456")).resolves.toEqual({ step: "reset_expired" });
        expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
        expect(client.idx.setFlow).toHaveBeenLastCalledWith("default");
      },
    );

    it("on_the_new_password_step_maps_to_reset_expired_without_finishing", async () => {
      client.idx.proceed.mockResolvedValueOnce(sessionExpiredTx("TERMINAL"));

      await expect(idxRecoveryPassword("Str0ng!Passw0rd")).resolves.toEqual({
        step: "reset_expired",
      });
      expect(calls("/auth/recovery/okta/finish")).toHaveLength(0);
    });

    it("on_resend_maps_to_reset_expired", async () => {
      client.idx.proceed.mockResolvedValueOnce(sessionExpiredTx("TERMINAL"));

      await expect(idxRecoveryResend()).resolves.toEqual({ step: "reset_expired" });
    });
  });

  it("an_expired_code_maps_to_reset_expired", async () => {
    client.idx.proceed.mockResolvedValueOnce({
      status: "TERMINAL",
      neededToProceed: [],
      messages: [{ class: "ERROR", i18n: { key: IDX_MESSAGE_KEYS.CODE_EXPIRED[0] } }],
      actions: {},
    } as unknown as IdxTransaction);

    expect((await idxRecoveryCode("123456")).step).toBe("reset_expired");
  });

  it("a_rejected_password_stays_on_set_new_password_with_password_policy", async () => {
    client.idx.proceed.mockResolvedValueOnce(
      resetTx({
        messages: [{ class: "ERROR", i18n: { key: IDX_MESSAGE_KEYS.PASSWORD_POLICY[0] } }],
      }),
    );

    const result = await idxRecoveryPassword("short");

    expect(result).toMatchObject({ step: "set_new_password", error: "password_policy" });
  });

  it.each(["password.current", "password.inHistory"])(
    "reusing_a_password_%s_stays_on_set_new_password_with_password_reused",
    async (key) => {
      // Live captures (2026-12-03): HTTP 401 on /idp/idx/challenge/answer.
      client.idx.proceed.mockResolvedValueOnce(
        resetTx({ messages: [{ class: "ERROR", i18n: { key } }] }),
      );

      const result = await idxRecoveryPassword("Str0ng!Passw0rd");

      expect(result).toEqual({ step: "set_new_password", error: "password_reused" });
      expect(calls("/auth/recovery/okta/finish")).toHaveLength(0);
    },
  );

  it("an_unknown_password_rejection_shows_oktas_text_on_set_new_password", async () => {
    client.idx.proceed.mockResolvedValueOnce(
      resetTx({
        messages: [
          {
            class: "ERROR",
            message: "Password cannot contain your username",
            i18n: { key: "password.username" },
          },
        ],
      }),
    );

    const result = await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(result).toEqual({
      step: "set_new_password",
      error: "password_rejected",
      errorMessage: "Password cannot contain your username",
    });
    expect(calls("/auth/recovery/okta/finish")).toHaveLength(0);
  });

  it("a_successful_reset_closes_at_the_bff_and_never_redeems_the_interaction_code", async () => {
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockResolvedValueOnce(json({ step: "password_updated" }));

    const result = await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(result).toEqual({ step: "password_updated" });
    expect(calls("/auth/recovery/okta/finish")).toHaveLength(1);
    expect(calls("/auth/signin/okta/complete")).toHaveLength(0); // no sign-in: MFA at next sign-in
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("the_finish_call_carries_the_attempts_state", async () => {
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockResolvedValueOnce(json({ step: "password_updated" }));

    await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(JSON.parse(String(calls("/auth/recovery/okta/finish")[0][1].body))).toEqual({
      state: STATE,
    });
  });

  it("a_finish_call_that_fails_once_is_retried", async () => {
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock
      .mockResolvedValueOnce(json({ detail: "try again" }, 503))
      .mockResolvedValueOnce(json({ step: "password_updated" }));

    const result = await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(result).toEqual({ step: "password_updated" });
    expect(calls("/auth/recovery/okta/finish")).toHaveLength(2);
  });

  it("a_reset_whose_finish_call_keeps_failing_still_shows_password_updated", async () => {
    // The password changed at Okta; a BFF outage must not tell the user the reset failed.
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockRejectedValue(new TypeError("network"));

    const result = await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(result).toEqual({ step: "password_updated" });
    expect(calls("/auth/recovery/okta/finish")).toHaveLength(2);
  });

  it("an_accepted_password_closes_at_the_bff_even_when_okta_asks_for_another_step", async () => {
    // Okta took the new password but wants something more (e.g. enrol another authenticator).
    client.idx.proceed.mockResolvedValueOnce(pending("select-authenticator-enroll"));
    fetchMock.mockResolvedValueOnce(json({ step: "password_updated" }));

    const result = await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(result).toEqual({ step: "password_updated" });
    expect(calls("/auth/recovery/okta/finish")).toHaveLength(1);
    expect(client.idx.clearTransactionMeta).toHaveBeenCalled();
  });

  it("the_reset_password_is_sent_without_asking_auth_js_for_tokens", async () => {
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockResolvedValueOnce(json({ step: "password_updated" }));

    await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(client.idx.proceed).toHaveBeenCalledWith(
      expect.objectContaining({ exchangeCodeForTokens: false }),
    );
    expect(client.token.exchangeCodeForTokens).not.toHaveBeenCalled();
  });

  // Live run (2026-12-02): auth-js keeps `recoverPassword` as its flow after a recovery, even after
  // the transaction is cleared, so the next sign-in in the same page was saved as a recovery and
  // failed on its password screen. Every sign-in or activation start must set the default flow.
  it("a_sign_in_after_a_recovery_starts_in_the_default_flow", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockResolvedValueOnce(pending(IDX_REMEDIATION.IDENTIFY));
    client.idx.proceed.mockResolvedValueOnce(
      pending(IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, IDX_AUTHENTICATOR.PASSWORD),
    );

    await idxIdentify(EMAIL);

    expect(client.idx.setFlow).toHaveBeenCalledWith("default");
    expect(client.idx.setFlow.mock.invocationCallOrder[0]).toBeLessThan(
      client.idx.start.mock.invocationCallOrder[0] ?? 0,
    );
  });

  it("an_activation_after_a_recovery_starts_in_the_default_flow", async () => {
    fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
    client.idx.start.mockRejectedValueOnce(new Error("stop here"));

    await idxActivationStart("activation-token");

    expect(client.idx.setFlow).toHaveBeenCalledWith("default");
    expect(client.idx.setFlow.mock.invocationCallOrder[0]).toBeLessThan(
      client.idx.start.mock.invocationCallOrder[0] ?? 0,
    );
  });

  it("a_finished_reset_puts_the_flow_back_to_default", async () => {
    client.idx.proceed.mockResolvedValueOnce(successTx());
    fetchMock.mockResolvedValueOnce(json({ step: "password_updated" }));

    await idxRecoveryPassword("Str0ng!Passw0rd");

    expect(client.idx.setFlow).toHaveBeenCalledWith("default");
  });

  it("resend_asks_okta_to_send_the_code_again", async () => {
    client.idx.proceed.mockResolvedValueOnce(emailCodeTx());

    const result = await idxRecoveryResend();

    expect(client.idx.proceed).toHaveBeenCalledWith(expect.objectContaining({ resend: true }));
    expect(result.step).toBe("reset_sent");
  });

  it("an_auth_js_error_resolves_to_failed", async () => {
    client.idx.proceed.mockRejectedValueOnce(new Error("network down"));

    expect(await idxRecoveryCode("123456")).toEqual({ step: "failed" });
  });

  describe("logging_a_failure", () => {
    it("a_step_it_does_not_know_is_logged_by_name_and_never_with_the_address_or_state", async () => {
      const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
      client.idx.start.mockResolvedValueOnce(pending(IDX_REMEDIATION.IDENTIFY));
      client.idx.proceed.mockResolvedValueOnce(pending("some-new-okta-step"));

      expect(await idxRecoveryStart(EMAIL)).toEqual({ step: "failed" });

      expect(warn).toHaveBeenCalledWith(
        "okta_idx_unhandled_step",
        expect.objectContaining({ context: "recovery_step", remediation: "some-new-okta-step" }),
      );
      const logged = JSON.stringify(warn.mock.calls);
      expect(logged).not.toContain(EMAIL);
      expect(logged).not.toContain(STATE);
      warn.mockRestore();
    });

    it("an_offer_without_password_or_email_is_logged_with_the_offered_authenticators", async () => {
      const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
      fetchMock.mockResolvedValueOnce(json({ step: "idx", state: STATE }));
      client.idx.start.mockResolvedValueOnce(pending(IDX_REMEDIATION.IDENTIFY));
      client.idx.proceed.mockResolvedValueOnce(
        pending(IDX_REMEDIATION.SELECT_AUTHENTICATOR, undefined, {
          neededToProceed: [
            {
              name: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
              value: [
                {
                  name: "authenticator",
                  options: [
                    {
                      label: "Passkeys",
                      value: {},
                      relatesTo: { key: IDX_AUTHENTICATOR.WEBAUTHN },
                    },
                  ],
                },
              ],
            },
          ],
        }),
      );

      expect(await idxRecoveryStart(EMAIL)).toEqual({ step: "failed" });

      expect(warn).toHaveBeenCalledWith(
        "okta_idx_unhandled_step",
        expect.objectContaining({
          context: "recovery_select_authenticator",
          offeredAuthenticators: [IDX_AUTHENTICATOR.WEBAUTHN],
        }),
      );
      warn.mockRestore();
    });

    it("a_thrown_error_is_logged_by_type_and_status_without_its_message", async () => {
      const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
      client.idx.proceed.mockRejectedValueOnce(Object.assign(new Error(EMAIL), { status: 500 }));

      expect(await idxRecoveryCode("123456")).toEqual({ step: "failed" });

      expect(warn).toHaveBeenCalledWith("okta_idx_call_failed", { error: "Error", status: 500 });
      expect(JSON.stringify(warn.mock.calls)).not.toContain(EMAIL);
      warn.mockRestore();
    });
  });
});
