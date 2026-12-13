import type { SigninStepResponse } from "@mckesson/api-types";
import { useRef, useState } from "react";
import { ApiError } from "../../services/onboardingApi";
import { useGoToStep } from "./useSignin";

export type StepOutcome =
  | { kind: "result"; result: SigninStepResponse }
  | { kind: "rate_limited" }
  | { kind: "recovered" };

// A status the screen asked to show itself (see `inline`): nothing was recovered or redirected.
export type InlineOutcome = { kind: "inline"; status: number };

// Runs one step call the same way on every screen: a 429 is reported to the
// screen (inline message); any other failure asks the server where the
// attempt really is and goes there (or to 3.14). `inline` lists other statuses the screen shows
// itself, for example a 422 on an email field (reported as { kind: "inline" }). Never runs twice
// at once.
export function useStepAction() {
  const { goToStep, recover } = useGoToStep();
  const [pending, setPending] = useState(false);
  // A ref, not state: two events in the same tick (double-click, Enter + click)
  // must not both get through, and state would still read false for both.
  const inFlight = useRef(false);

  // Without `inline` the outcome is exactly as before; with it, `inline` can be returned too.
  async function run(call: () => Promise<SigninStepResponse>): Promise<StepOutcome | null>;
  async function run(
    call: () => Promise<SigninStepResponse>,
    inline: readonly number[],
  ): Promise<StepOutcome | InlineOutcome | null>;
  async function run(
    call: () => Promise<SigninStepResponse>,
    inline: readonly number[] = [],
  ): Promise<StepOutcome | InlineOutcome | null> {
    if (inFlight.current) return null;
    inFlight.current = true;
    setPending(true);
    try {
      return { kind: "result", result: await call() };
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) return { kind: "rate_limited" };
      if (err instanceof ApiError && inline.includes(err.status)) {
        return { kind: "inline", status: err.status };
      }
      await recover();
      return { kind: "recovered" };
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return { run, pending, goToStep };
}
