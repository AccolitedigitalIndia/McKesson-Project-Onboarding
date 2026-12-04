import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSessionTimeout } from "../useSessionTimeout";

// The hook drives the real session monitor against a faked /auth/session and
// /auth/session/extend, so this follows the whole 1.9a/1.9b flow: warning,
// "Stay signed in", and the sign-out when the server ends the session.

type Reply = { status: number; body?: unknown };

function stubServer(replies: { status: Reply[]; extend: Reply[] }) {
  const calls: Array<{ url: string; method: string }> = [];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method });
    const queue = url.endsWith("/extend") ? replies.extend : replies.status;
    const next = queue.length > 1 ? queue.shift()! : queue[0];
    return new Response(JSON.stringify(next.body ?? {}), { status: next.status });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

const tick = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

describe("useSessionTimeout (1.9a / 1.9b)", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("warns inside the warning window and 'Stay signed in' restarts the timer", async () => {
    const calls = stubServer({
      status: [{ status: 200, body: { expiresIn: 25, warningSeconds: 30 } }],
      extend: [{ status: 200, body: { expiresIn: 60, warningSeconds: 30 } }],
    });
    const onExpired = vi.fn();
    const { result } = renderHook(() => useSessionTimeout(true, onExpired));

    await tick(1_000);
    expect(result.current.state.phase).toBe("warning");
    expect(result.current.state.secondsLeft).toBeLessThanOrEqual(25);

    let stayed = false;
    await act(async () => {
      stayed = await result.current.stayActive();
    });

    expect(stayed).toBe(true);
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/auth/session/extend"))).toBe(
      true,
    );
    expect(result.current.state.phase).toBe("active");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("signs out once, only after the server confirms the session is over", async () => {
    stubServer({
      status: [{ status: 200, body: { expiresIn: 3, warningSeconds: 30 } }, { status: 401 }],
      extend: [{ status: 401 }],
    });
    const onExpired = vi.fn();
    const { result } = renderHook(() => useSessionTimeout(true, onExpired));

    await tick(1_000);
    expect(result.current.state.phase).toBe("warning");
    expect(onExpired).not.toHaveBeenCalled(); // the local countdown alone ends nothing

    await tick(5_000); // the countdown reaches zero, the server answers 401
    expect(result.current.state.phase).toBe("expired");
    expect(onExpired).toHaveBeenCalledTimes(1);

    await tick(10_000);
    expect(onExpired).toHaveBeenCalledTimes(1); // never fires twice
  });

  it("does nothing while signed out", async () => {
    const calls = stubServer({ status: [{ status: 401 }], extend: [{ status: 401 }] });
    const onExpired = vi.fn();
    renderHook(() => useSessionTimeout(false, onExpired));

    await tick(60_000);

    expect(calls).toHaveLength(0);
    expect(onExpired).not.toHaveBeenCalled();
  });
});
