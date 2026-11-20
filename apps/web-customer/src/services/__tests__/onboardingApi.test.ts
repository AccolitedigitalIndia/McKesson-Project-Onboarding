import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const getToken = vi.fn<() => Promise<string | null>>();
vi.mock("../../lib/auth", () => ({ authProvider: { getToken: () => getToken() } }));

import { ApiError, fetchMe } from "../onboardingApi";

const fetchMock = vi.fn();

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  fetchMock.mockReset();
  getToken.mockReset();
  vi.unstubAllGlobals();
});

describe("apiFetch", () => {
  it("cookie mode: sends credentials and no Authorization header", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await fetchMe();

    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.credentials).toBe("include");
    expect(new Headers(init.headers).has("Authorization")).toBe(false);
  });

  it("mock mode: sends Bearer token and credentials", async () => {
    getToken.mockResolvedValue("jwt-123");
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await fetchMe();

    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.credentials).toBe("include");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer jwt-123");
  });

  it("maps error responses to ApiError with the status", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(jsonResponse({ detail: "nope" }, 401));

    await expect(fetchMe()).rejects.toMatchObject({ name: "ApiError", status: 401 });
    await expect(fetchMe()).rejects.toBeInstanceOf(ApiError);
  });

  it("falls back to the status when the error body is not JSON", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(new Response("boom", { status: 500 }));

    await expect(fetchMe()).rejects.toMatchObject({ status: 500, message: "HTTP 500" });
  });
});
