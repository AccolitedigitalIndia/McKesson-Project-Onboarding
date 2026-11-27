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

  it("keeps the reference of the standard error envelope on the ApiError", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(
      jsonResponse(
        {
          detail: "Forbidden",
          error: { code: "access_denied", message: "No access.", reference: "req-42" },
        },
        403,
      ),
    );

    await expect(fetchMe()).rejects.toMatchObject({ status: 403, reference: "req-42" });
  });

  it("has no reference when the body is not an envelope", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Forbidden" }, 403));

    const error = await fetchMe().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).reference).toBeUndefined();
  });

  it("never exposes the server's error text, only the status and the reference", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(
      jsonResponse(
        { detail: "secret SQL text", error: { code: "x", message: "m", reference: "r" } },
        500,
      ),
    );

    const error = (await fetchMe().catch((e: unknown) => e)) as ApiError;
    expect(error.message).toBe("HTTP 500");
  });

  it("falls back to the status when the error body is not JSON", async () => {
    getToken.mockResolvedValue(null);
    fetchMock.mockResolvedValue(new Response("boom", { status: 500 }));

    await expect(fetchMe()).rejects.toMatchObject({ status: 500, message: "HTTP 500" });
  });
});
