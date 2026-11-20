import { describe, expect, it, vi } from "vitest";
import { createBffAuthProvider } from "../bff";

const paths = { loginPath: "/auth/login", logoutPath: "/auth/logout", mePath: "/auth/me" };

function jsonResponse(status: number, body: unknown = {}): Response {
  return new Response(JSON.stringify(body), { status });
}

describe("createBffAuthProvider", () => {
  it("is authenticated after /auth/me returns 200 and sends the cookie", async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { sub: "u1", email: "a@b.c" }));
    const provider = createBffAuthProvider({ ...paths, fetchFn });

    await provider.init();

    expect(fetchFn).toHaveBeenCalledWith("/auth/me", { credentials: "include" });
    expect(provider.isAuthenticated()).toBe(true);
    await expect(provider.getUser()).resolves.toMatchObject({ email: "a@b.c" });
    await expect(provider.getToken()).resolves.toBeNull();
  });

  it("is signed out when /auth/me returns 401", async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(401));
    const provider = createBffAuthProvider({ ...paths, fetchFn });

    await provider.init();

    expect(provider.isAuthenticated()).toBe(false);
    await expect(provider.getUser()).resolves.toBeNull();
  });

  it("is signed out when the BFF is unreachable", async () => {
    const fetchFn = vi.fn().mockRejectedValue(new TypeError("network"));
    const provider = createBffAuthProvider({ ...paths, fetchFn });

    await provider.init();

    expect(provider.isAuthenticated()).toBe(false);
  });

  it("only checks the session once", async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, {}));
    const provider = createBffAuthProvider({ ...paths, fetchFn });

    await provider.init();
    await provider.init();

    expect(fetchFn).toHaveBeenCalledTimes(1);
  });

  it("signIn navigates the browser to the BFF login route", async () => {
    const navigate = vi.fn();
    const provider = createBffAuthProvider({ ...paths, fetchFn: vi.fn(), navigate });

    await expect(provider.signIn()).resolves.toEqual({ kind: "redirect" });

    expect(navigate).toHaveBeenCalledWith("/auth/login");
  });

  it("signOut posts to the BFF, clears state and returns to /login", async () => {
    const navigate = vi.fn();
    const onSignOut = vi.fn();
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { email: "a@b.c" }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const provider = createBffAuthProvider({ ...paths, fetchFn, navigate, onSignOut });
    await provider.init();

    provider.signOut();

    expect(onSignOut).toHaveBeenCalled();
    expect(provider.isAuthenticated()).toBe(false);
    expect(fetchFn).toHaveBeenLastCalledWith("/auth/logout", {
      method: "POST",
      credentials: "include",
    });
    await vi.waitFor(() => expect(navigate).toHaveBeenCalledWith("/login"));
  });
});
