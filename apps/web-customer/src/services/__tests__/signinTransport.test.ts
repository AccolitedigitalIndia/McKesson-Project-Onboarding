import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const transportRef = vi.hoisted(() => ({ value: "gateway" as "gateway" | "okta_js" }));

vi.mock("@mckesson/api-types", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mckesson/api-types")>();
  return {
    ...actual,
    WEB_ENV: {
      ...actual.WEB_ENV,
      get signinTransport() {
        return transportRef.value;
      },
    },
  };
});
vi.mock("../signinApi", () => ({
  fetchSigninState: vi.fn(),
  postIdentify: vi.fn().mockResolvedValue({ step: "gateway" }),
  postPassword: vi.fn(),
  postCode: vi.fn(),
  postResendCode: vi.fn(),
  postCancelSignin: vi.fn(),
  postPasskeyOptions: vi.fn(),
  postPasskeySignin: vi.fn(),
  postSwitchMethod: vi.fn(),
  postPasskeyLost: vi.fn().mockResolvedValue({ step: "gateway" }),
  postOktaLostPasskey: vi.fn().mockResolvedValue(undefined),
  postPasskeyReplaceOptions: vi.fn(),
  postPasskeyReplace: vi.fn(),
  postPasskeyReplaceSkip: vi.fn(),
  postActivationStart: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationPasskeyOptions: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationSkipPasskey: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationContinue: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationPassword: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationMfa: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationMfaResend: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationPasskey: vi.fn().mockResolvedValue({ step: "gateway" }),
}));
vi.mock("../signin/oktaIdxTransport", () => ({
  idxActivationStart: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationPasskeyOptions: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationSkipPasskey: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationEmail: vi.fn(),
  idxActivationPassword: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationMfa: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationMfaResend: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationPasskey: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxState: vi.fn(),
  idxIdentify: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxPassword: vi.fn(),
  idxCode: vi.fn(),
  idxResendCode: vi.fn(),
  idxCancel: vi.fn(),
  idxPasskeyOptions: vi.fn(),
  idxPasskeySignin: vi.fn(),
  idxSwitchMethod: vi.fn(),
}));

import * as idx from "../signin/oktaIdxTransport";
import * as gateway from "../signinApi";
import * as transport from "../signinTransport";
import { postIdentify, postPasskeyLost, postSwitchMethod } from "../signinTransport";

afterEach(() => {
  vi.clearAllMocks();
});

describe("signinTransport", () => {
  it("uses the gateway implementation by default", async () => {
    transportRef.value = "gateway";
    await expect(postIdentify("a@b.com")).resolves.toEqual({ step: "gateway" });
    expect(gateway.postIdentify).toHaveBeenCalledWith("a@b.com");
    expect(idx.idxIdentify).not.toHaveBeenCalled();
  });

  it("uses the okta-auth-js implementation when selected, at call time", async () => {
    transportRef.value = "okta_js";
    await expect(postIdentify("a@b.com")).resolves.toEqual({ step: "okta_js" });
    expect(idx.idxIdentify).toHaveBeenCalledWith("a@b.com");
    expect(gateway.postIdentify).not.toHaveBeenCalled();
  });

  it("routes switch-method to the selected transport", async () => {
    transportRef.value = "okta_js";
    await postSwitchMethod("passkey");
    expect(idx.idxSwitchMethod).toHaveBeenCalledWith("passkey");
    expect(gateway.postSwitchMethod).not.toHaveBeenCalled();
  });

  it("sends 'Can't use your passkey?' to the gateway, or to the password with okta_js", async () => {
    transportRef.value = "gateway";
    await expect(postPasskeyLost()).resolves.toEqual({ step: "gateway" });
    expect(gateway.postPasskeyLost).toHaveBeenCalledTimes(1);

    vi.clearAllMocks();
    transportRef.value = "okta_js";
    await postPasskeyLost();
    // The BFF is told (it offers a new passkey after the code), then Okta goes to the password.
    expect(gateway.postOktaLostPasskey).toHaveBeenCalledTimes(1);
    expect(idx.idxSwitchMethod).toHaveBeenCalledWith("password");
    expect(gateway.postPasskeyLost).not.toHaveBeenCalled();
  });

  it("still goes to the password with okta_js when the BFF cannot be told", async () => {
    transportRef.value = "okta_js";
    vi.mocked(gateway.postOktaLostPasskey).mockRejectedValueOnce(new Error("offline"));
    vi.mocked(idx.idxSwitchMethod).mockResolvedValueOnce({ step: "password" });

    await expect(postPasskeyLost()).resolves.toEqual({ step: "password" });
  });

  it("each_activation_export_follows_the_transport_flag", async () => {
    const cases = [
      ["postActivationStart", "idxActivationStart", ["synthetic-token"]],
      ["postActivationPassword", "idxActivationPassword", ["Synthetic-Passw0rd!"]],
      ["postActivationPasskeyOptions", "idxActivationPasskeyOptions", []],
      ["postActivationSkipPasskey", "idxActivationSkipPasskey", []],
      ["postActivationMfa", "idxActivationMfa", ["123456"]],
      ["postActivationMfaResend", "idxActivationMfaResend", []],
      ["postActivationPasskey", "idxActivationPasskey", [{ id: "synthetic-credential" }]],
    ] as const;
    for (const [exportName, idxName, args] of cases) {
      const call = transport[exportName] as (...a: unknown[]) => Promise<unknown>;
      const gatewayFn = gateway[exportName] as unknown as ReturnType<typeof vi.fn>;
      const idxFn = idx[idxName] as unknown as ReturnType<typeof vi.fn>;

      transportRef.value = "gateway";
      await expect(call(...args)).resolves.toEqual({ step: "gateway" });
      expect(gatewayFn).toHaveBeenCalledWith(...args);
      expect(idxFn).not.toHaveBeenCalled();

      vi.clearAllMocks();
      transportRef.value = "okta_js";
      await expect(call(...args)).resolves.toEqual({ step: "okta_js" });
      expect(idxFn).toHaveBeenCalledWith(...args);
      expect(gatewayFn).not.toHaveBeenCalled();
      vi.clearAllMocks();
    }
  });
});

// The invitation link opens the Log In step for the invited email, Continue goes to Create
// password, then the passkey, then the one emailed code. With okta_js the transport steers Okta
// into that order; this only adds the Log In step in front.
describe("invitation Log In step with okta_js", () => {
  const EMAIL = "invitee@example.com";

  beforeEach(async () => {
    transportRef.value = "okta_js";
    // A link that cannot be resumed ends any earlier attempt's Log In step.
    vi.mocked(idx.idxActivationStart).mockResolvedValueOnce({ step: "invitation_expired" });
    await transport.postActivationStart("reset");
    vi.clearAllMocks();
  });

  it("shows_the_invited_email_first_then_continue_goes_to_create_password", async () => {
    vi.mocked(idx.idxActivationStart).mockResolvedValueOnce({ step: "create_password" });
    vi.mocked(idx.idxActivationEmail).mockReturnValue(EMAIL);
    vi.mocked(idx.idxState).mockResolvedValue({ step: "create_password" });

    await expect(transport.postActivationStart("synthetic-token")).resolves.toEqual({
      step: "activation_signin",
      email: EMAIL,
    });
    // The Log In screen mounting reads the state: still the Log In step.
    await expect(transport.fetchSigninState()).resolves.toEqual({
      step: "activation_signin",
      email: EMAIL,
    });

    await expect(transport.postActivationContinue()).resolves.toEqual({ step: "create_password" });
    await expect(transport.fetchSigninState()).resolves.toEqual({ step: "create_password" });
    // Continue only reads: nothing is submitted to Okta.
    expect(idx.idxActivationPassword).not.toHaveBeenCalled();
  });

  it("the_code_step_before_the_password_is_also_behind_the_log_in_step", async () => {
    // A policy that asks for the email first: the code was already sent at the link.
    vi.mocked(idx.idxActivationStart).mockResolvedValueOnce({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
    vi.mocked(idx.idxActivationEmail).mockReturnValue(EMAIL);
    vi.mocked(idx.idxState).mockResolvedValue({ step: "enroll_mfa" });

    await expect(transport.postActivationStart("synthetic-token")).resolves.toEqual({
      step: "activation_signin",
      email: EMAIL,
    });
    await expect(transport.postActivationContinue()).resolves.toEqual({ step: "enroll_mfa" });
  });

  it("goes_straight_to_create_password_when_okta_names_nobody", async () => {
    vi.mocked(idx.idxActivationStart).mockResolvedValueOnce({ step: "create_password" });
    vi.mocked(idx.idxActivationEmail).mockReturnValue(undefined);

    await expect(transport.postActivationStart("synthetic-token")).resolves.toEqual({
      step: "create_password",
    });
  });

  it.each([
    ["an expired link", { step: "invitation_expired" }],
    ["an account that already exists", { step: "existing_account" }],
    ["a failed attempt", { step: "failed" }],
    ["the passkey step", { step: "create_passkey" }],
    ["a failed passkey", { step: "create_passkey", error: "passkey_failed" }],
  ] as const)("does_not_put_the_log_in_step_in_front_of_%s", async (_name, result) => {
    vi.mocked(idx.idxActivationStart).mockResolvedValueOnce(result);
    vi.mocked(idx.idxActivationEmail).mockReturnValue(EMAIL);

    await expect(transport.postActivationStart("synthetic-token")).resolves.toEqual(result);
  });

  it("continue_shows_where_the_attempt_really_is", async () => {
    vi.mocked(idx.idxState).mockResolvedValue({ step: "create_passkey" });

    await expect(transport.postActivationContinue()).resolves.toEqual({ step: "create_passkey" });
  });

  it("a_new_link_asks_for_the_log_in_step_again", async () => {
    vi.mocked(idx.idxActivationEmail).mockReturnValue(EMAIL);
    vi.mocked(idx.idxActivationStart).mockResolvedValue({ step: "create_password" });
    vi.mocked(idx.idxState).mockResolvedValue({ step: "create_password" });

    await transport.postActivationStart("first");
    await transport.postActivationContinue();
    await expect(transport.postActivationStart("second")).resolves.toMatchObject({
      step: "activation_signin",
    });
  });

  it("sign_in_state_reads_are_untouched_when_no_activation_is_waiting", async () => {
    vi.mocked(idx.idxState).mockResolvedValue({ step: "password" });

    await expect(transport.fetchSigninState()).resolves.toEqual({ step: "password" });
  });

  it("reads_the_held_3_12_step_from_the_bff_when_okta_has_no_attempt", async () => {
    vi.mocked(idx.idxState).mockResolvedValue({ step: "email" });
    vi.mocked(gateway.fetchSigninState).mockResolvedValue({ step: "replace_passkey" });

    await expect(transport.fetchSigninState()).resolves.toEqual({ step: "replace_passkey" });
  });

  it("any_other_bff_step_or_a_bff_error_stays_the_email_step_with_okta_js", async () => {
    vi.mocked(idx.idxState).mockResolvedValue({ step: "email" });
    vi.mocked(gateway.fetchSigninState).mockResolvedValueOnce({ step: "code" });
    await expect(transport.fetchSigninState()).resolves.toEqual({ step: "email" });

    vi.mocked(gateway.fetchSigninState).mockRejectedValueOnce(new Error("offline"));
    await expect(transport.fetchSigninState()).resolves.toEqual({ step: "email" });
  });

  it("the_gateway_keeps_its_own_continue", async () => {
    transportRef.value = "gateway";

    await expect(transport.postActivationContinue()).resolves.toEqual({ step: "gateway" });
    expect(gateway.postActivationContinue).toHaveBeenCalledTimes(1);
    expect(idx.idxState).not.toHaveBeenCalled();
  });
});
