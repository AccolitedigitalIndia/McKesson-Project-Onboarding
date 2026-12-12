import { afterEach, describe, expect, it, vi } from "vitest";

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
vi.mock("../signinApi", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../signinApi")>()),
  postRecoveryStart: vi.fn().mockResolvedValue({ step: "gateway" }),
  postRecoveryResend: vi.fn().mockResolvedValue({ step: "gateway" }),
  postRecoveryPassword: vi.fn().mockResolvedValue({ step: "gateway" }),
  postRecoveryToken: vi.fn().mockResolvedValue({ step: "gateway" }),
}));
vi.mock("../signin/oktaIdxTransport", () => ({
  idxRecoveryStart: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxRecoveryCode: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxRecoveryResend: vi.fn().mockResolvedValue({ step: "okta_js" }),
  idxRecoveryPassword: vi.fn().mockResolvedValue({ step: "okta_js" }),
}));

import * as idx from "../signin/oktaIdxTransport";
import * as gateway from "../signinApi";
import * as transport from "../signinTransport";

afterEach(() => {
  vi.clearAllMocks();
});

describe("signinTransport recovery", () => {
  it("uses the gateway recovery routes by default", async () => {
    transportRef.value = "gateway";

    await expect(transport.postRecoveryStart("a@b.com")).resolves.toEqual({ step: "gateway" });
    await transport.postRecoveryResend();
    await transport.postRecoveryPassword("Pw1!aaaaaaaa");

    expect(gateway.postRecoveryStart).toHaveBeenCalledWith("a@b.com");
    expect(gateway.postRecoveryResend).toHaveBeenCalled();
    expect(gateway.postRecoveryPassword).toHaveBeenCalledWith("Pw1!aaaaaaaa");
    expect(idx.idxRecoveryStart).not.toHaveBeenCalled();
  });

  it("runs recovery in the browser with okta_js", async () => {
    transportRef.value = "okta_js";

    await expect(transport.postRecoveryStart("a@b.com")).resolves.toEqual({ step: "okta_js" });
    await transport.postRecoveryCode("123456");
    await transport.postRecoveryResend();
    await transport.postRecoveryPassword("Pw1!aaaaaaaa");

    expect(idx.idxRecoveryStart).toHaveBeenCalledWith("a@b.com");
    expect(idx.idxRecoveryCode).toHaveBeenCalledWith("123456");
    expect(idx.idxRecoveryResend).toHaveBeenCalled();
    expect(idx.idxRecoveryPassword).toHaveBeenCalledWith("Pw1!aaaaaaaa");
    expect(gateway.postRecoveryStart).not.toHaveBeenCalled();
  });

  it("has no emailed code in the gateway transport (that flow uses a link)", async () => {
    transportRef.value = "gateway";

    await expect(transport.postRecoveryCode("123456")).rejects.toThrow("only used with okta_js");
    expect(idx.idxRecoveryCode).not.toHaveBeenCalled();
  });

  it("keeps the link token exchange on the gateway route", async () => {
    transportRef.value = "okta_js";

    await transport.postRecoveryToken("tok");

    expect(gateway.postRecoveryToken).toHaveBeenCalledWith("tok");
  });
});
