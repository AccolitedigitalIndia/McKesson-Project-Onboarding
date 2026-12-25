/**
 * Fast forward of the Workflow Test Console: the pure decisions (no network, no React). The playback
 * page's "Fast forward to" plays the case on its own, choosing the first (expected) answer and firing
 * the outside events, until the chosen step starts (or, for "End of the case", until it is closed).
 * The console does the same on the real engine from the browser: this file says WHAT to do on one tick,
 * `FastForwardBar` does it.
 */

import type { WfAnswerOption, WfExpectedEvent, WfStepInstance, WfTask } from "@mckesson/api-types";
import { hinSample, lookupAnswerSample, playableEvents } from "./consolePayloads";
import type { ApproveInput } from "./wfConsoleApi";

export type FastForwardTarget = 2 | 3 | 4 | 5 | 6 | "end";

export const FAST_FORWARD_TARGETS: { value: string; label: string }[] = [
  { value: "2", label: "Step 2" },
  { value: "3", label: "Step 3" },
  { value: "4", label: "Step 4" },
  { value: "5", label: "Step 5" },
  { value: "6", label: "Step 6" },
  { value: "end", label: "End of the case (all steps)" },
];

/** The tooltip of the playback page's control, word for word. */
export const FAST_FORWARD_TIP =
  "Works at any time: it starts a new case if there is none, if the case has ended or if the case is already at or past the chosen step; otherwise it carries on with the case in progress. It plays the case on its own, choosing the first (expected) option and firing the outside events, until the step starts. 'End of the case' drives every step through the happiest path and completes every task on the way";

/** The wording of the text a required note gets. */
export const FAST_FORWARD_NOTE = "Fast forward (Workflow Test Console)";

export const parseTarget = (value: string): FastForwardTarget =>
  value === "end" ? "end" : (Number(value) as FastForwardTarget);

/** The events the playback page does not fire (its SKIP_EXT): the reminder, the bounce, the expiry, and a declined
 *  document (the happy path signs every document). */
export const SKIPPED_EVENTS = /(bounced|reminder|expired|lockout|locked_out|declined|\.due$)/;

/** An answer that leaves the happy path: never chosen while another answer exists. */
const UNHAPPY =
  /(terminat|cancel|fail|declin|pause|\bhold\b|lock|reject|not[_ ]found|outage|error)/i;

/** The number of the step a code belongs to (S41 and S42 are Step 4, S03 is Step 3, S05 is Step 5). The
 *  name of the started step ("Step 4: ...") wins; the code is the fallback for a step not started. */
export function stepNumber(
  code: string | null,
  instances: readonly WfStepInstance[],
): number | null {
  if (!code) return null;
  const named = /^Step (\d+)/.exec(instances.find((s) => s.code === code)?.name ?? "");
  if (named) return Number(named[1]);
  const digits = /^S(\d)(\d)$/.exec(code);
  if (!digits) return null;
  return Number(digits[1] === "0" ? digits[2] : digits[1]);
}

/** Has a step of the target number started in this case? Always false for "end". */
export function targetReached(
  target: FastForwardTarget,
  instances: readonly WfStepInstance[],
): boolean {
  if (target === "end") return false;
  return instances.some((s) => s.started_at !== null && stepNumber(s.code, instances) === target);
}

/** Once the target has started only the work of the steps before it is touched; before that, all of it. */
export function isMine(
  target: FastForwardTarget,
  reached: boolean,
  code: string | null,
  instances: readonly WfStepInstance[],
): boolean {
  if (target === "end" || !reached) return true;
  const n = stepNumber(code, instances);
  return n === null || n < target;
}

/** The first answer that stays on the happy path (the first one when they all leave it). */
export function expectedAnswer(options: readonly WfAnswerOption[]): WfAnswerOption | undefined {
  return options.find((o) => !UNHAPPY.test(`${o.status} ${o.label}`)) ?? options[0];
}

/** A task the customer completes by uploading a document (the console's Upload button). */
export function uploadOf(task: WfTask): { documentType: string; fileName: string } | null {
  const type = task.context["Document type"];
  if (task.role !== "primary" || task.user_type !== "external" || typeof type !== "string") {
    return null;
  }
  return { documentType: type, fileName: `${type}.pdf` };
}

export type AnswerPlan =
  | { kind: "answer"; input: ApproveInput; label: string }
  | { kind: "need_owner"; role: string }
  | { kind: "skip" };

/** What to send for one open task. A task with no answer, no asked value and no completion event only
 *  waits for an outside event: it is skipped (the events are fired from the expected list). */
export function planTask(task: WfTask, tenantCode: string, ownerUid: string | null): AnswerPlan {
  const option = expectedAnswer(task.answer_options);
  if (!option && !task.completion_event_type && task.asks_identifiers.length === 0) {
    return { kind: "skip" };
  }
  if (option?.ask_owner && !ownerUid) return { kind: "need_owner", role: option.owner_role ?? "" };
  const askIds = option ? option.ask_identifiers : task.asks_identifiers;
  const askValues = option ? option.ask_values : task.asks_values;
  const identifiers: Record<string, string> = {};
  for (const type of askIds) {
    identifiers[type] =
      type === "hin" ? hinSample(tenantCode) || "HINTEST" : `TEST-${type.toUpperCase()}`;
  }
  const values: Record<string, unknown> = {};
  for (const field of askValues) values[field] = "Test value";
  if (option?.ask_data) values[option.ask_data] = lookupAnswerSample(task.context) ?? {};
  return {
    kind: "answer",
    label: option?.label ?? task.title,
    input: {
      taskId: task.task_id,
      ...(option ? { answer: option.status } : {}),
      identifiers,
      values,
      ...(option?.ask_owner && ownerUid ? { ownerUserUid: ownerUid } : {}),
      ...(option?.requires_note ? { note: FAST_FORWARD_NOTE } : {}),
    },
  };
}

/** A fired offer is not fired again for this many ticks (a restarted step may wait for it again). */
export const REFIRE_AFTER_TICKS = 6;

export const offerKey = (o: WfExpectedEvent): string =>
  [
    o.event_type,
    o.status ?? "",
    JSON.stringify(o.values_template),
    JSON.stringify(o.identifiers_template),
  ].join("|");

/** The outside events to send on this tick: those a started step waits for, of the steps that are mine,
 *  not the skipped ones, and not fired a moment ago. */
export function eventsToFire(args: {
  expected: readonly WfExpectedEvent[];
  instances: readonly WfStepInstance[];
  target: FastForwardTarget;
  reached: boolean;
  firedAt: ReadonlyMap<string, number>;
  tick: number;
}): WfExpectedEvent[] {
  const { expected, instances, target, reached, firedAt, tick } = args;
  return playableEvents(expected, new Set())
    .filter((o) => !SKIPPED_EVENTS.test(o.event_type))
    .filter(
      (o) =>
        o.for_steps.length === 0 || o.for_steps.some((s) => isMine(target, reached, s, instances)),
    )
    .filter((o) => {
      const last = firedAt.get(offerKey(o));
      return last === undefined || tick - last >= REFIRE_AFTER_TICKS;
    });
}

export type FastForwardState = {
  tick: number;
  reachedAtTick: number | null;
  quiet: number;
  idle: number;
};

export type Verdict =
  | { done: false }
  | { done: true; reason: "reached" | "closed" | "ended" | "stuck" | "too_long" };

export const REACHED_QUIET_TICKS = 2;
export const REACHED_MAX_TICKS = 3; // about 4.5 s at one tick every 1.5 s
export const STUCK_AFTER_TICKS = 20;
export const MAX_TICKS = 400;

/** After a tick: is the fast forward finished? `moves` is how much was sent on it. */
export function verdictAfter(args: {
  target: FastForwardTarget;
  caseStatus: string;
  reached: boolean;
  moves: number;
  state: FastForwardState;
}): Verdict {
  const { target, caseStatus, reached, moves, state } = args;
  if (caseStatus === "complete") return { done: true, reason: "closed" };
  if (caseStatus === "cancelled") return { done: true, reason: "ended" };
  if (target !== "end" && reached) {
    const since = state.reachedAtTick === null ? 0 : state.tick - state.reachedAtTick;
    if (state.quiet >= REACHED_QUIET_TICKS || since >= REACHED_MAX_TICKS) {
      return { done: true, reason: "reached" };
    }
  }
  if (moves === 0 && state.idle >= STUCK_AFTER_TICKS) return { done: true, reason: "stuck" };
  if (state.tick >= MAX_TICKS) return { done: true, reason: "too_long" };
  return { done: false };
}

export const STOP_TEXT: Record<string, string> = {
  reached: "Fast forwarded: the step started.",
  closed: "Fast forward finished: every step ran on the happiest path and the case is closed.",
  ended: "Fast forward stopped: the case ended.",
  stuck: "Fast forward stopped: nothing more can be done on its own. Open tasks need a person.",
  too_long: "Fast forward stopped: it ran too long.",
  stopped: "Fast forward stopped.",
};

/** The targets still worth choosing: a step number whose steps have all finished is left out ("end" always stays). */
export function openTargets(
  instances: readonly WfStepInstance[],
): { value: string; label: string }[] {
  return FAST_FORWARD_TARGETS.filter((t) => {
    if (t.value === "end") return true;
    const mine = instances.filter((s) => stepNumber(s.code, instances) === Number(t.value));
    return !(mine.length > 0 && mine.every((s) => s.done_at !== null));
  });
}
