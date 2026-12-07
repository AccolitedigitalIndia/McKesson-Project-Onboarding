import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../onboardingApi";
import {
  fetchSigninState,
  postActivationContinue,
  postActivationStart,
  postCode,
  postIdentify,
  postOktaLostPasskey,
  postOktaRecoveryFinish,
  postPassword,
} from "../signinApi";

const fetchMock = vi.fn();

beforeEach(() => vi.stubGlobal("fetch", fetchMock));
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

function respond(body: unknown, status = 200) {
  fetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status }));
}

describe("signinApi", () => {
  it("posts each step same-origin with the cookie and no Authorization header", async () => {
    respond({ step: "password", maskedEmail: "d••••••@example.com" });
    await postIdentify("demo@example.com");

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/auth/signin/identify");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(JSON.stringify(init.headers ?? {})).not.toContain("Authorization");
    expect(JSON.parse(String(init.body))).toEqual({ email: "demo@example.com" });
  });

  // The reset's closing call must survive a tab that closes right after Okta accepts the new
  // password (otherwise the user's old sessions are not ended). Only that call is keepalive.
  it("sends the reset's finish call with keepalive, and no other step", async () => {
    respond({ step: "password_updated" });
    await postOktaRecoveryFinish("state-1");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/auth/recovery/okta/finish");
    expect(init.keepalive).toBe(true);
    expect(init.credentials).toBe("include");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ state: "state-1" });

    fetchMock.mockClear();
    respond({ step: "password" });
    await postIdentify("demo@example.com");
    expect((fetchMock.mock.calls[0] as [string, RequestInit])[1].keepalive).toBeUndefined();
  });

  it("does not retry inside the api call (the transport decides)", async () => {
    fetchMock.mockRejectedValue(new TypeError("network"));
    await expect(postOktaRecoveryFinish("state-1")).rejects.toThrow("network");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("opens an invitation on the Log In step, with the invited email", async () => {
    respond({
      step: "activation_signin",
      email: "new@clinic.example",
      maskedEmail: "n••@clinic.example",
    });
    const result = await postActivationStart("dev-invite-token");
    expect(result.step).toBe("activation_signin");
    expect(result.email).toBe("new@clinic.example");
    expect((fetchMock.mock.calls[0] as [string])[0]).toBe("/auth/activation/start");
  });

  it("continues from the invitation's Log In step to Create password", async () => {
    respond({ step: "create_password", maskedEmail: "n••@clinic.example" });
    await expect(postActivationContinue()).resolves.toMatchObject({ step: "create_password" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/auth/activation/continue");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
  });

  it("reads the current step with a GET", async () => {
    respond({ step: "email" });
    await expect(fetchSigninState()).resolves.toEqual({ step: "email" });
    expect((fetchMock.mock.calls[0] as [string, RequestInit])[1].method).toBe("GET");
  });

  it("returns inline errors as data, not exceptions", async () => {
    respond({ step: "password", error: "invalid_password" });
    await expect(postPassword("nope")).resolves.toMatchObject({ error: "invalid_password" });
  });

  it("rejects a response that does not match the contract", async () => {
    respond({ step: "teleport" });
    await expect(postCode("123456")).rejects.toThrow();
  });

  it("turns HTTP errors into ApiError without the server text", async () => {
    respond({ detail: "internal stack trace" }, 429);
    const err = await postIdentify("demo@example.com").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(429);
    expect((err as ApiError).message).not.toContain("stack");
  });

  it("marks a lost passkey with a body-less 204 and fails on an error status", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await expect(postOktaLostPasskey()).resolves.toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/auth/signin/okta/lost-passkey");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");

    fetchMock.mockResolvedValue(new Response(null, { status: 403 }));
    await expect(postOktaLostPasskey()).rejects.toBeInstanceOf(ApiError);
  });
});
