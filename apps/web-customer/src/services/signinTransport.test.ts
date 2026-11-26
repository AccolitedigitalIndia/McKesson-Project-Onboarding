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
vi.mock("./signinApi", () => ({
  fetchSigninState: vi.fn(),
  postIdentify: vi.fn().mockResolvedValue({ step: "gateway" }),
  postPassword: vi.fn(),
  postCode: vi.fn(),
  postResendCode: vi.fn(),
  postCancelSignin: vi.fn(),
  postPasskeyOptions: vi.fn(),
  postPasskeySignin: vi.fn(),
  postSwitchMethod: vi.fn(),
}));
vi.mock("./signin/oktaIdxTransport", () => ({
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

import * as idx from "./signin/oktaIdxTransport";
import * as gateway from "./signinApi";
import { postIdentify, postSwitchMethod } from "./signinTransport";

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
});
