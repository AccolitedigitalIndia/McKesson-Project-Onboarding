import type { WfWorkflowDetail } from "@mckesson/api-types";
import { useIsFetching, useIsMutating } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import {
  FAST_FORWARD_TIP,
  REFIRE_AFTER_TICKS,
  STOP_TEXT,
  eventsToFire,
  isMine,
  offerKey,
  openTargets,
  parseTarget,
  planTask,
  targetReached,
  uploadOf,
  verdictAfter,
  type FastForwardState,
} from "../../lib/consoleFastForward";
import { fileFor, teamDocumentRows } from "../../lib/consoleDocuments";
import { setFastForwardFrozen } from "../../lib/consoleFreeze";
import { signingRows } from "../../lib/consoleSigning";
import { playEventPayload } from "../../lib/consolePayloads";
import {
  fetchStaffWithRole,
  useApproveTask,
  useOnboardingTasks,
  useSendEvent,
  useUploadDocument,
  useConsoleKey,
  useWorkflowDetail,
} from "../../lib/wfConsoleApi";
import { ConsoleButton, Muted, errorText } from "./consoleParts";

const TICK_MS = 1500;
const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * The playback page's "Fast forward to": plays the open case on its own on the real engine, answering
 * each open task with its first (expected) answer and sending the outside events a started step waits
 * for, until the chosen step starts (or, for the end, until the case is closed). The decisions are in
 * lib/consoleFastForward.ts; this component only sends them, one tick every 1.5 s.
 */
export function FastForwardBar({ detail }: { detail: WfWorkflowDetail }) {
  const onboardingId = detail.onboarding_id;
  const detailQuery = useWorkflowDetail(onboardingId);
  const tasksQuery = useOnboardingTasks(onboardingId);
  const approve = useApproveTask();
  const sendEvent = useSendEvent();
  const upload = useUploadDocument();
  const [target, setTarget] = useState("4");
  const [running, setRunning] = useState(false);
  // Steps already finished are not offered; while it plays the list stays as it was when it started.
  const [offered, setOffered] = useState(() => openTargets(detail.step_instances));
  useEffect(() => {
    if (running) return;
    const next = openTargets(detail.step_instances);
    setOffered(next);
    setTarget((cur) => (next.some((t) => t.value === cur) ? cur : (next[0]?.value ?? "end")));
  }, [detail.step_instances, running]);
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState(true);
  // The screen stays frozen while the fast forward plays and until the last refresh has come in.
  const base = useConsoleKey();
  const mutating = useIsMutating();
  const fetching = useIsFetching({ queryKey: base });
  const [holding, setHolding] = useState(false);
  useEffect(() => {
    if (running) {
      setHolding(true);
      return;
    }
    if (!holding || mutating > 0 || fetching > 0) return;
    const timer = setTimeout(() => setHolding(false), 800);
    return () => clearTimeout(timer);
  }, [running, holding, mutating, fetching]);
  // the general overlay stays away while this one is drawn; leaving the page lets it go
  useEffect(() => {
    setFastForwardFrozen(running || holding);
    return () => setFastForwardFrozen(false);
  }, [running, holding]);
  const stopped = useRef(false);

  // leaving the page stops the loop
  useEffect(
    () => () => {
      stopped.current = true;
    },
    [],
  );

  const over = ["complete", "cancelled"].includes(detail.status);

  async function run() {
    const goal = parseTarget(target);
    stopped.current = false;
    setRunning(true);
    setStatus("Fast forward started.");
    const state: FastForwardState = { tick: 0, reachedAtTick: null, quiet: 0, idle: 0 };
    const firedAt = new Map<string, number>();
    const uploadedAt = new Map<string, number>();
    const answered = new Set<string>();
    const owners = new Map<string, string | null>();
    const ownerFor = async (role: string): Promise<string | null> => {
      if (!owners.has(role)) {
        const staff = await fetchStaffWithRole(role).catch(() => []);
        owners.set(role, staff[0]?.user_id ?? null);
      }
      return owners.get(role) ?? null;
    };
    try {
      const first = (await detailQuery.refetch()).data;
      if (goal !== "end" && first && targetReached(goal, first.step_instances)) {
        setStatus(
          `Step ${goal} has already started in this case. Start a new case in the Start tab to fast forward to it.`,
        );
        return;
      }
      while (!stopped.current) {
        state.tick += 1;
        const d = (await detailQuery.refetch()).data;
        const tasks = (await tasksQuery.refetch()).data ?? [];
        if (!d) break;
        const reached = targetReached(goal, d.step_instances);
        if (reached && state.reachedAtTick === null) state.reachedAtTick = state.tick;
        let moves = 0;
        for (const task of tasks) {
          if (stopped.current) break;
          if (answered.has(task.task_id) || !isMine(goal, reached, task.step, d.step_instances)) {
            continue;
          }
          try {
            const file = uploadOf(task);
            if (file) {
              await upload.mutateAsync({ onboardingId, ...file });
              answered.add(task.task_id);
              moves += 1;
              continue;
            }
            let plan = planTask(task, d.tenant_code, null);
            if (plan.kind === "need_owner") {
              plan = planTask(task, d.tenant_code, await ownerFor(plan.role));
            }
            if (plan.kind !== "answer") continue;
            await approve.mutateAsync(plan.input);
            answered.add(task.task_id);
            moves += 1;
            setStatus(`Answered: ${task.title.split("\n")[0]}`);
          } catch (error) {
            answered.add(task.task_id); // not tried again: a person looks at it
            setStatus(`Could not answer "${task.title.split("\n")[0]}": ${errorText(error)}`);
          }
        }
        // The documents nobody answers with a task: the team documents of Step 3 (waiting for upload, or
        // failed) and the documents of an open signing packet (S42, S45). Each is uploaded so that its
        // simulated check passes; the check (and, for a packet, DocuSign's webhook) follows on its own.
        const documents = [
          ...teamDocumentRows(d.facts)
            .filter((r) => r.standing === "waiting" || r.standing === "failed")
            .map((r) => ({ step: r.doc.step, documentType: r.doc.documentType })),
          ...signingRows(d.facts, tasks),
        ];
        for (const doc of documents) {
          if (stopped.current) break;
          if (!isMine(goal, reached, doc.step, d.step_instances)) continue;
          const last = uploadedAt.get(doc.documentType);
          if (last !== undefined && state.tick - last < REFIRE_AFTER_TICKS) continue;
          uploadedAt.set(doc.documentType, state.tick);
          try {
            await upload.mutateAsync({
              onboardingId,
              documentType: doc.documentType,
              fileName: fileFor(doc.documentType, true),
            });
            moves += 1;
            setStatus(`Uploaded: ${doc.documentType}`);
          } catch (error) {
            setStatus(`Could not upload ${doc.documentType}: ${errorText(error)}`);
          }
        }
        const offers = eventsToFire({
          expected: d.expected_events,
          instances: d.step_instances,
          target: goal,
          reached,
          firedAt,
          tick: state.tick,
        });
        for (const offer of offers) {
          if (stopped.current) break;
          firedAt.set(offerKey(offer), state.tick);
          try {
            await sendEvent.mutateAsync(playEventPayload(onboardingId, offer));
            moves += 1;
            setStatus(`Sent the event ${offer.event_type}`);
          } catch (error) {
            setStatus(`Could not send ${offer.event_type}: ${errorText(error)}`);
          }
        }
        state.quiet = moves > 0 ? 0 : state.quiet + 1;
        state.idle = moves > 0 ? 0 : state.idle + 1;
        const verdict = verdictAfter({ target: goal, caseStatus: d.status, reached, moves, state });
        if (verdict.done) {
          setStatus(STOP_TEXT[verdict.reason] ?? "");
          return;
        }
        await sleep(TICK_MS);
      }
      setStatus(STOP_TEXT.stopped ?? "");
    } catch (error) {
      setStatus(errorText(error));
    } finally {
      setRunning(false);
    }
  }

  return (
    <section className="border-slate-20 mb-4 rounded-lg border bg-white p-4">
      {running || holding ? (
        <div
          role="status"
          aria-live="polite"
          aria-busy="true"
          className="fixed inset-0 z-[60] flex cursor-wait flex-col items-center justify-center gap-3 bg-white/80"
        >
          <div
            aria-hidden="true"
            className="border-slate-40 size-10 animate-spin rounded-full border-4 border-t-sky-700"
          />
          <span className="text-slate text-sm font-semibold">
            Fast forward is playing the case. The screen is frozen until everything is ready.
          </span>
          {status ? <span className="text-slate-80 text-sm">{status}</span> : null}
          {running ? (
            <ConsoleButton
              onClick={() => {
                stopped.current = true;
              }}
            >
              Stop
            </ConsoleButton>
          ) : null}
        </div>
      ) : null}
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="text-slate flex w-full items-center gap-2 text-left text-lg font-semibold"
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
        Fast forward
        {!open && running ? (
          <span role="status" className="text-slate-80 text-sm font-normal">
            Running… {status}
          </span>
        ) : null}
      </button>
      {open ? (
        <div className="mt-2">
          <div className="flex flex-wrap items-center gap-2">
            <label title={FAST_FORWARD_TIP} className="text-sm">
              Fast forward to{" "}
              <select
                aria-label="Fast forward to"
                value={target}
                disabled={running}
                onChange={(event) => setTarget(event.target.value)}
                className="border-slate-40 rounded border bg-white px-2 py-1"
              >
                {offered.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
            <ConsoleButton
              primary
              disabled={over && !running}
              title={FAST_FORWARD_TIP}
              onClick={() => {
                if (running) stopped.current = true;
                else void run();
              }}
            >
              {running ? "Stop" : "Go"}
            </ConsoleButton>
            {status ? (
              <span role="status" className="text-slate-80 text-sm">
                {status}
              </span>
            ) : null}
          </div>
          <Muted>
            Plays this case on its own: the first (expected) answer of every task, and the outside
            events a started step waits for, until the chosen step starts.
          </Muted>
        </div>
      ) : null}
    </section>
  );
}
