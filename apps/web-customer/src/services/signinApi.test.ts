import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/auth", () => ({ authProvider: { getToken: async () => null } }));

import { ApiError } from "./onboardingApi";
import { fetchSigninState, postCode, postIdentify, postPassword } from "./signinApi";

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
});
