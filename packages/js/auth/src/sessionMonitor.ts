// Watches the server-side session's idle timeout so the app can warn before it
// ends (screen 1.9a) and send the user to "You've been signed out" (1.9b).
//
// The server is the source of truth: GET <sessionPath> returns the seconds
// left WITHOUT counting as activity; POST <extendPath> counts as activity.
// While the user is active (mouse, keys, touch, scroll) the monitor quietly
// extends at most once per `keepAliveMs`. Inside the warning window activity
// no longer extends on its own: the user must choose "Stay logged in".
//
// The local clock never ends a session on its own: before reporting
// "expired" the monitor asks the server, so another tab (or API calls) that
// kept the session alive is respected. Only the server's 401 means expired.

export type SessionPhase = "active" | "warning" | "expired";

export interface SessionState {
  phase: SessionPhase;
  secondsLeft: number;
}

export interface SessionStatus {
  expiresIn: number;
  warningSeconds: number;
}

export interface SessionMonitorConfig {
  sessionPath: string;
  extendPath: string;
  onChange: (state: SessionState) => void;
  pollMs?: number;
  warningPollMs?: number;
  keepAliveMs?: number;
  // Injection points for tests.
  fetchFn?: typeof fetch;
  now?: () => number;
  target?: Pick<Window, "addEventListener" | "removeEventListener">;
  setIntervalFn?: (fn: () => void, ms: number) => unknown;
  clearIntervalFn?: (id: unknown) => void;
}

export interface SessionMonitor {
  start(): void;
  stop(): void;
  // "Stay logged in": extend now, whatever the phase. False if it failed.
  stayActive(): Promise<boolean>;
  // Re-read the status from the server (e.g. when the tab becomes visible).
  refresh(): Promise<void>;
}

const ACTIVITY_EVENTS = ["pointerdown", "keydown", "scroll", "touchstart", "mousemove"] as const;

function parseStatus(body: unknown): SessionStatus | null {
  if (typeof body !== "object" || body === null) return null;
  const { expiresIn, warningSeconds } = body as Record<string, unknown>;
  if (typeof expiresIn !== "number" || !Number.isFinite(expiresIn) || expiresIn < 0) return null;
  if (typeof warningSeconds !== "number" || !Number.isFinite(warningSeconds)) return null;
  return { expiresIn, warningSeconds: Math.max(0, warningSeconds) };
}

export function createSessionMonitor(config: SessionMonitorConfig): SessionMonitor {
  const doFetch = config.fetchFn ?? ((...args) => fetch(...args));
  const now = config.now ?? (() => Date.now());
  const target = config.target ?? window;
  const setIntervalFn =
    config.setIntervalFn ?? ((fn: () => void, ms: number) => setInterval(fn, ms));
  const clearIntervalFn = config.clearIntervalFn ?? ((id: unknown) => clearInterval(id as number));
  const pollMs = config.pollMs ?? 30_000;
  const warningPollMs = config.warningPollMs ?? 10_000;
  const keepAliveMs = config.keepAliveMs ?? 60_000;

  let expiresAt = 0; // epoch ms; 0 until the first status arrives
  let warningMs = 0;
  let lastActivity = 0;
  let lastExtend = now();
  let lastExtendAttempt = 0;
  let lastPoll = 0;
  let phase: SessionPhase = "active";
  let lastEmitted = "";
  let timer: unknown = null;
  let started = false;
  let generation = 0; // bumps on stop(): late responses from before are ignored
  let checkingExpiry = false;

  function emit(next: SessionPhase) {
    phase = next;
    const secondsLeft = Math.max(0, Math.ceil((expiresAt - now()) / 1000));
    const key = `${phase}:${phase === "active" ? "" : secondsLeft}`;
    if (key === lastEmitted) return; // only when the phase or shown second changes
    lastEmitted = key;
    config.onChange({ phase, secondsLeft });
  }

  type ReadResult = "ok" | "expired" | "failed";

  async function read(path: string, init?: RequestInit): Promise<ReadResult> {
    const gen = generation;
    try {
      const res = await doFetch(path, { credentials: "include", ...init });
      if (gen !== generation || !started) return "failed"; // stopped meanwhile
      if (res.status === 401) {
        expiresAt = now();
        emit("expired");
        return "expired";
      }
      if (!res.ok) return "failed"; // transient: keep the last known timing
      const status = parseStatus(await res.json());
      if (gen !== generation || !started || status === null) return "failed";
      expiresAt = now() + status.expiresIn * 1000;
      warningMs = status.warningSeconds * 1000;
      return "ok";
    } catch {
      return "failed";
    }
  }

  async function refresh() {
    if (!started) return;
    lastPoll = now();
    if ((await read(config.sessionPath)) === "ok") tick();
  }

  async function stayActive(): Promise<boolean> {
    if (!started) return false;
    lastExtendAttempt = now();
    const result = await read(config.extendPath, { method: "POST" });
    if (result !== "ok") return false;
    lastExtend = now();
    tick();
    return true;
  }

  function onActivity() {
    lastActivity = now();
  }

  async function confirmExpiry() {
    // The local countdown reached zero: ask the server before ending anything.
    if (checkingExpiry) return;
    checkingExpiry = true;
    try {
      lastPoll = now();
      const result = await read(config.sessionPath);
      if (result === "ok") tick(); // still alive (extended elsewhere)
      // "expired" already emitted; "failed": try again on the next tick.
    } finally {
      checkingExpiry = false;
    }
  }

  function tick() {
    if (!started || phase === "expired" || expiresAt === 0) return;
    const left = expiresAt - now();
    if (left <= 0) {
      void confirmExpiry();
      return;
    }
    if (left <= warningMs) {
      emit("warning");
      // Keep checking the server so an extension from another tab ends the warning.
      if (now() - lastPoll >= warningPollMs) void refresh();
      return;
    }
    // Active: keep the session alive while the user is working.
    // A failed keep-alive retries after 15s, not every second.
    if (
      lastActivity > lastExtend &&
      now() - lastExtend >= keepAliveMs &&
      now() - lastExtendAttempt >= 15_000
    ) {
      void stayActive();
    } else if (now() - lastPoll >= pollMs) {
      void refresh();
    }
    emit("active");
  }

  return {
    start() {
      if (started) return;
      started = true;
      // capture: scroll does not bubble, so inner scroll areas need capture.
      for (const name of ACTIVITY_EVENTS) {
        target.addEventListener(name, onActivity, { passive: true, capture: true });
      }
      timer = setIntervalFn(tick, 1000);
      void refresh();
    },
    stop() {
      if (!started) return;
      started = false;
      generation += 1;
      for (const name of ACTIVITY_EVENTS) {
        target.removeEventListener(name, onActivity, { capture: true });
      }
      if (timer !== null) clearIntervalFn(timer);
      timer = null;
    },
    stayActive,
    refresh,
  };
}
