import { createRoute } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { RATE_LIMITED, REPLACE_PASSKEY_SCREEN } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { createPasskey, PasskeyError, passkeysSupported } from "../../lib/webauthn";
import {
  postPasskeyReplace,
  postPasskeyReplaceOptions,
  postPasskeyReplaceSkip,
} from "../../services/signinTransport";
import { Route as rootRoute } from "../__root";
import { Alert, Button, Heading, Intro, ProgressRing, TextButton } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/new-passkey",
  component: ReplacePasskeyScreen,
});

type Phase = "idle" | "waiting" | "cancelled" | "failed" | "unsupported";

// 3.12 Set up a new passkey: the customer could not use their passkey (3.11) and signed in
// with the password and the emailed code. A new passkey replaces the old ones; "Not now"
// keeps them. Either way the session starts after this screen.
function ReplacePasskeyScreen() {
  const { ready, error: stepError } = useRequireStep("replace_passkey");
  const { run, pending, goToStep } = useStepAction();
  const [phase, setPhase] = useState<Phase>("idle");
  const [rateLimited, setRateLimited] = useState(false);
  // The pending browser prompt; aborted when the user leaves, cancels or chooses Not now,
  // so an abandoned prompt can never finish later and move them anywhere.
  const prompt = useRef<AbortController | null>(null);
  useEffect(() => () => prompt.current?.abort(), []);

  useEffect(() => {
    if (!ready) return;
    if (!passkeysSupported()) setPhase("unsupported");
    else if (stepError === "passkey_failed") setPhase("failed"); // a refresh after a failure
  }, [ready, stepError]);

  async function setUp() {
    // The buttons stay focusable while busy (aria-disabled): a repeat click lands here.
    if (pending || phase === "waiting") return;
    prompt.current?.abort();
    const controller = new AbortController();
    prompt.current = controller;
    setRateLimited(false);
    const fresh = await run(postPasskeyReplaceOptions);
    if (controller.signal.aborted || !fresh) return;
    if (fresh.kind === "rate_limited") {
      setPhase("failed");
      return setRateLimited(true);
    }
    if (fresh.kind === "recovered") return setPhase("failed");
    if (fresh.result.step !== "replace_passkey") return void goToStep(fresh.result);
    const options = fresh.result.passkeyOptions;
    if (!options) return setPhase("failed");
    setPhase("waiting");
    let credential: Record<string, unknown>;
    try {
      credential = await createPasskey(options, controller.signal);
    } catch (err) {
      if (controller.signal.aborted) return; // cancelled, Not now, or left the screen
      setPhase(err instanceof PasskeyError ? err.kind : "failed");
      return;
    }
    if (controller.signal.aborted) return;
    const outcome = await run(() => postPasskeyReplace(credential));
    if (controller.signal.aborted) return;
    if (outcome?.kind === "rate_limited") {
      setPhase("failed");
      return setRateLimited(true);
    }
    if (outcome?.kind !== "result" || outcome.result.step === "replace_passkey") {
      return setPhase("failed");
    }
    await goToStep(outcome.result);
  }

  function cancelPrompt() {
    prompt.current?.abort();
    setPhase("cancelled");
  }

  async function notNow() {
    prompt.current?.abort();
    setRateLimited(false);
    const outcome = await run(postPasskeyReplaceSkip);
    if (outcome?.kind === "rate_limited") return setRateLimited(true);
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  const message = rateLimited
    ? RATE_LIMITED
    : phase === "cancelled"
      ? REPLACE_PASSKEY_SCREEN.cancelled
      : phase === "failed"
        ? REPLACE_PASSKEY_SCREEN.failed
        : phase === "unsupported"
          ? REPLACE_PASSKEY_SCREEN.unsupported
          : null;
  const retrying = phase === "cancelled" || phase === "failed";

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <div className="flex flex-col gap-2">
          <Heading>{REPLACE_PASSKEY_SCREEN.title}</Heading>
          <Intro>{REPLACE_PASSKEY_SCREEN.body}</Intro>
        </div>
        {phase === "waiting" && (
          <div className="flex flex-col gap-2">
            <p role="status" className="text-text-legal flex items-center gap-3 text-sm">
              <ProgressRing size={28} />
              {REPLACE_PASSKEY_SCREEN.waiting}
            </p>
            <p className="text-sm leading-6">
              <TextButton onClick={cancelPrompt}>{REPLACE_PASSKEY_SCREEN.cancel}</TextButton>
            </p>
          </div>
        )}
        {message && <Alert>{message}</Alert>}
        {phase === "unsupported" ? (
          <Button fullWidth onClick={() => void notNow()} aria-disabled={pending}>
            {REPLACE_PASSKEY_SCREEN.continue}
          </Button>
        ) : (
          <div className="flex flex-col gap-4">
            {phase !== "waiting" && (
              <Button fullWidth onClick={() => void setUp()} aria-disabled={pending}>
                {retrying ? REPLACE_PASSKEY_SCREEN.tryAgain : REPLACE_PASSKEY_SCREEN.setUp}
              </Button>
            )}
            <div className="flex flex-col gap-1.5">
              <Button
                fullWidth
                variant="secondary"
                onClick={() => void notNow()}
                aria-disabled={pending}
                aria-describedby="not-now-hint"
              >
                {REPLACE_PASSKEY_SCREEN.notNow}
              </Button>
              <p id="not-now-hint" className="text-slate-80 text-xs leading-4">
                {REPLACE_PASSKEY_SCREEN.notNowHint}
              </p>
            </div>
          </div>
        )}
      </div>
    </SignInLayout>
  );
}
