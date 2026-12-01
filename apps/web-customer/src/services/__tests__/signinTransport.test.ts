import { afterEach, describe, expect, it, vi } from "vitest";

const transportRef = vi.hoisted(() => ({ value: "gateway" as "gateway" | "okta_js" }));

vi.mock("@lasso/api-types", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@lasso/api-types")>();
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
  postActivationStart: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationMethod: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationBack: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationVerify: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationResend: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationPassword: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationMfa: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationMfaResend: vi.fn().mockResolvedValue({ step: "gateway" }),
  postActivationPasskey: vi.fn().mockResolvedValue({ step: "gateway" }),
}));
vi.mock("../signin/oktaIdxTransport", () => ({
  idxActivationStart: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationMethod: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationBack: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationVerify: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxActivationResend: vi.fn().mockResolvedValue({ step: "okta_js" }),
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
import { postIdentify, postSwitchMethod } from "../signinTransport";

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

  it("each_activation_export_follows_the_transport_flag", async () => {
    const cases = [
      ["postActivationStart", "idxActivationStart", ["synthetic-token"]],
      ["postActivationMethod", "idxActivationMethod", ["password"]],
      ["postActivationBack", "idxActivationBack", [true]],
      ["postActivationVerify", "idxActivationVerify", ["123456"]],
      ["postActivationResend", "idxActivationResend", []],
      ["postActivationPassword", "idxActivationPassword", ["Synthetic-Passw0rd!"]],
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
    // The default for "back" is no passkey failure, on both transports.
    transportRef.value = "okta_js";
    await transport.postActivationBack();
    expect(idx.idxActivationBack).toHaveBeenCalledWith(false);
  });
});
