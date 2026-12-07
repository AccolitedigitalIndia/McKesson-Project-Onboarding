import { describe, expect, it, vi } from "vitest";
import { createSessionMonitor, type SessionState } from "../sessionMonitor";

type Reply = { status: number; body?: unknown };
const ALIVE: Reply = { status: 200, body: { expiresIn: 1800, warningSeconds: 300 } };

function setup(statuses: Reply[]) {
  let clock = 1_000_000;
  const calls: Array<{ url: string; method: string }> = [];
  const queue = [...statuses];
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? "GET" });
    const next = queue.shift() ?? ALIVE;
    return new Response(JSON.stringify(next.body ?? {}), { status: next.status });
  });
  const listeners: Record<string, () => void> = {};
  let tick: () => void = () => undefined;
  const states: SessionState[] = [];
  const monitor = createSessionMonitor({
    sessionPath: "/auth/session",
    extendPath: "/auth/session/extend",
    onChange: (s) => states.push(s),
    fetchFn: fetchFn as unknown as typeof fetch,
    now: () => clock,
    target: {
      addEventListener: (name: string, fn: EventListenerOrEventListenerObject) => {
        listeners[name] = fn as () => void;
      },
      removeEventListener: () => undefined,
    } as unknown as Window,
    setIntervalFn: (fn) => {
      tick = fn;
      return 1;
    },
    clearIntervalFn: () => undefined,
  });
  const flush = () => new Promise((r) => setTimeout(r, 0));
  return {
    monitor,
    calls,
    states,
    queue,
    advance: async (ms: number) => {
      clock += ms;
      tick();
      await flush();
    },
    activity: () => listeners.keydown?.(),
    last: () => states[states.length - 1],
    posts: () => calls.filter((c) => c.method === "POST").length,
    flush,
  };
}

describe("createSessionMonitor", () => {
  it("warns inside the warning window", async () => {
    const t = setup([{ status: 200, body: { expiresIn: 305, warningSeconds: 300 } }]);
    t.monitor.start();
    await t.flush();
    expect(t.last()?.phase).toBe("active");
    await t.advance(6_000);
    expect(t.last()).toEqual({ phase: "warning", secondsLeft: 299 });
  });

  it("only expires when the server confirms it", async () => {
    const t = setup([
      { status: 200, body: { expiresIn: 5, warningSeconds: 300 } },
      { status: 401 }, // the confirmation: the server says the session is gone
    ]);
    t.monitor.start();
    await t.flush();
    await t.advance(6_000); // local clock hits zero -> asks the server
    expect(t.last()?.phase).toBe("expired");
  });

  it("an extension in another tab ends the warning instead of signing out", async () => {
    const t = setup([
      { status: 200, body: { expiresIn: 20, warningSeconds: 300 } },
      { status: 200, body: { expiresIn: 1800, warningSeconds: 300 } }, // extended elsewhere
    ]);
    t.monitor.start();
    await t.flush();
    await t.advance(1_000);
    expect(t.last()?.phase).toBe("warning");
    await t.advance(10_000); // warning-phase poll
    await t.advance(1_000);
    expect(t.last()?.phase).toBe("active");
  });

  it("the local clock reaching zero does not end the session on its own", async () => {
    const t = setup([
      { status: 200, body: { expiresIn: 3, warningSeconds: 300 } },
      ALIVE, // the confirmation shows the session is still alive
    ]);
    t.monitor.start();
    await t.flush();
    await t.advance(4_000);
    await t.advance(1_000);
    expect(t.states.some((s) => s.phase === "expired")).toBe(false);
  });

  it("reading the status never extends; activity extends at most once per minute", async () => {
    const t = setup([ALIVE]);
    t.monitor.start();
    await t.flush();
    t.activity();
    await t.advance(30_000);
    expect(t.posts()).toBe(0);
    t.activity();
    await t.advance(31_000);
    expect(t.posts()).toBe(1);
  });

  it("activity alone does not dismiss the warning; stayActive does", async () => {
    const t = setup([{ status: 200, body: { expiresIn: 200, warningSeconds: 300 } }, ALIVE]);
    t.monitor.start();
    await t.flush();
    t.activity();
    await t.advance(1_000);
    expect(t.last()?.phase).toBe("warning");
    expect(t.posts()).toBe(0);
    await expect(t.monitor.stayActive()).resolves.toBe(true);
    expect(t.last()?.phase).toBe("active");
  });

  it("a failed extend reports false and keeps the warning", async () => {
    const t = setup([
      { status: 200, body: { expiresIn: 200, warningSeconds: 300 } },
      { status: 503 },
    ]);
    t.monitor.start();
    await t.flush();
    await t.advance(1_000);
    await expect(t.monitor.stayActive()).resolves.toBe(false);
    expect(t.last()?.phase).toBe("warning");
  });

  it("a 401 from the server means the session is over", async () => {
    const t = setup([{ status: 401 }]);
    t.monitor.start();
    await t.flush();
    expect(t.last()?.phase).toBe("expired");
  });

  it("a transient error or malformed body keeps the last known timing", async () => {
    const t = setup([ALIVE, { status: 503 }, { status: 200, body: { expiresIn: "soon" } }]);
    t.monitor.start();
    await t.flush();
    await t.monitor.refresh();
    await t.monitor.refresh();
    await t.advance(1000);
    expect(t.last()?.phase).toBe("active");
  });

  it("responses that arrive after stop() are ignored", async () => {
    const t = setup([{ status: 401 }]);
    t.monitor.start(); // request in flight
    t.monitor.stop();
    await t.flush();
    expect(t.states).toHaveLength(0);
  });
});
