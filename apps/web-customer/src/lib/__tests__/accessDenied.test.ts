import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../services/onboardingApi";
import { parseReference } from "../../routes/access-denied";
import {
  handleApiError,
  isAccessDenied,
  isUnauthorized,
  SKIP_ACCESS_DENIED,
  setAccessDeniedHandler,
  setUnauthorizedHandler,
} from "../accessDenied";
import { queryClient } from "../queryClient";

afterEach(() => {
  setAccessDeniedHandler(null);
  setUnauthorizedHandler(null);
  queryClient.clear();
});

describe("access denied", () => {
  it("only a 403 counts as access denied", () => {
    expect(isAccessDenied(new ApiError(403))).toBe(true);
    for (const status of [400, 401, 404, 422, 500]) {
      expect(isAccessDenied(new ApiError(status))).toBe(false);
    }
    expect(isAccessDenied(new Error("boom"))).toBe(false);
    expect(isAccessDenied(null)).toBe(false);
  });

  it("hands the reference to the handler on a 403", () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    handleApiError(new ApiError(403, "Forbidden", "req-1"));
    expect(handler).toHaveBeenCalledWith("req-1");
  });

  it("does nothing for any other error", () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    handleApiError(new ApiError(401));
    handleApiError(new ApiError(404));
    handleApiError(new ApiError(500));
    handleApiError(new Error("network"));
    expect(handler).not.toHaveBeenCalled();
  });

  it("does not fail when no screen is registered", () => {
    expect(() => handleApiError(new ApiError(403))).not.toThrow();
  });

  it("a query that fails with 403 reaches the handler", async () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    await queryClient
      .fetchQuery({
        queryKey: ["denied"],
        queryFn: () => Promise.reject(new ApiError(403, "Forbidden", "req-q")),
      })
      .catch(() => undefined);
    expect(handler).toHaveBeenCalledWith("req-q");
  });

  it("a mutation that fails with 403 reaches the handler", async () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    await queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationFn: () => Promise.reject(new ApiError(403, "Forbidden", "req-m")),
      })
      .execute(undefined)
      .catch(() => undefined);
    expect(handler).toHaveBeenCalledWith("req-m");
  });

  it("a sign-in mutation (SKIP_ACCESS_DENIED) that fails with 403 does not", async () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    const error = await queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationFn: () => Promise.reject(new ApiError(403, "Forbidden", "req-s")),
        meta: SKIP_ACCESS_DENIED,
      })
      .execute(undefined)
      .catch((err: unknown) => err);
    expect(handler).not.toHaveBeenCalled();
    // The caller still gets the error to handle on its own screen.
    expect(isAccessDenied(error)).toBe(true);
  });

  it("a sign-in query (SKIP_ACCESS_DENIED) that fails with 403 does not", async () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    const error = await queryClient
      .fetchQuery({
        queryKey: ["signin-state"],
        queryFn: () => Promise.reject(new ApiError(403, "Forbidden", "req-sq")),
        meta: SKIP_ACCESS_DENIED,
      })
      .catch((err: unknown) => err);
    expect(handler).not.toHaveBeenCalled();
    expect(isAccessDenied(error)).toBe(true); // the screen still gets the error
  });

  it("other mutation meta does not opt out", async () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    await queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationFn: () => Promise.reject(new ApiError(403, "Forbidden", "req-o")),
        meta: { skipAccessDenied: "yes" },
      })
      .execute(undefined)
      .catch(() => undefined);
    expect(handler).toHaveBeenCalledWith("req-o");
  });

  it("a query that fails with 404 does not", async () => {
    const handler = vi.fn();
    setAccessDeniedHandler(handler);
    await queryClient
      .fetchQuery({
        queryKey: ["missing"],
        queryFn: () => Promise.reject(new ApiError(404)),
      })
      .catch(() => undefined);
    expect(handler).not.toHaveBeenCalled();
  });
});

describe("session ended (401)", () => {
  it("only a 401 counts as unauthorized", () => {
    expect(isUnauthorized(new ApiError(401))).toBe(true);
    for (const status of [400, 403, 404, 500]) {
      expect(isUnauthorized(new ApiError(status))).toBe(false);
    }
    expect(isUnauthorized(new Error("boom"))).toBe(false);
  });

  it("a 401 reaches the unauthorized handler and not the access-denied one", () => {
    const unauthorized = vi.fn();
    const denied = vi.fn();
    setUnauthorizedHandler(unauthorized);
    setAccessDeniedHandler(denied);
    handleApiError(new ApiError(401));
    expect(unauthorized).toHaveBeenCalledTimes(1);
    expect(denied).not.toHaveBeenCalled();
  });

  it("a 403 does not sign the user out", () => {
    const unauthorized = vi.fn();
    setUnauthorizedHandler(unauthorized);
    handleApiError(new ApiError(403, "Forbidden", "req-1"));
    handleApiError(new ApiError(500));
    expect(unauthorized).not.toHaveBeenCalled();
  });

  it("does not fail when no handler is registered", () => {
    expect(() => handleApiError(new ApiError(401))).not.toThrow();
  });

  it("a query that fails with 401 reaches the handler", async () => {
    const unauthorized = vi.fn();
    setUnauthorizedHandler(unauthorized);
    await queryClient
      .fetchQuery({ queryKey: ["expired"], queryFn: () => Promise.reject(new ApiError(401)) })
      .catch(() => undefined);
    expect(unauthorized).toHaveBeenCalledTimes(1);
  });

  it("a mutation that fails with 401 reaches the handler", async () => {
    const unauthorized = vi.fn();
    setUnauthorizedHandler(unauthorized);
    await queryClient
      .getMutationCache()
      .build(queryClient, { mutationFn: () => Promise.reject(new ApiError(401)) })
      .execute(undefined)
      .catch(() => undefined);
    expect(unauthorized).toHaveBeenCalledTimes(1);
  });
});

describe("the access-denied screen's reference", () => {
  it("keeps a plain reference", () => {
    expect(parseReference({ ref: "0af7651916cd43dd8448eb211c80319c" })).toEqual({
      ref: "0af7651916cd43dd8448eb211c80319c",
    });
    expect(parseReference({ ref: "req-123_a.b" })).toEqual({ ref: "req-123_a.b" });
  });

  it("drops anything that is not a short plain token", () => {
    for (const ref of ["", "<script>alert(1)</script>", "a b", "x".repeat(65), 42, null]) {
      expect(parseReference({ ref })).toEqual({});
    }
    expect(parseReference({})).toEqual({});
  });
});
