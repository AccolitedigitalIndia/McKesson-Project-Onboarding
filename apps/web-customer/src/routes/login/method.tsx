import { createRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { PASSKEY_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useCancelSignin } from "../../hooks/signin/useSignin";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { getPasskey, PasskeyError } from "../../lib/webauthn";
import {
  postPasskeyLost,
  postPasskeyOptions,
  postPasskeySignin,
  postSwitchMethod,
} from "../../services/signinTransport";
import { Route as rootRoute } from "../__root";
import { Alert, Button, Divider, Heading, Intro, ProgressRing, TextButton } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/method",
  component: ChooseSigninMethodScreen,
});

// 3.3 Choose how to log in (accounts with a passkey): the first factor, a
// passkey or the password. Either one is followed by the emailed code (3.4).
// Accounts without a passkey go straight to the password screen instead.
function ChooseSigninMethodScreen() {
  const { ready, maskedEmail } = useRequireStep("passkey");
  const { run, pending, goToStep } = useStepAction();
  const cancel = useCancelSignin();
  const navigate = useNavigate();
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Cancel a pending browser prompt if the user leaves or switches method.
  const prompt = useRef<AbortController | null>(null);
  useEffect(() => () => prompt.current?.abort(), []);

  async function handleUsePasskey() {
    setError(null);
    const options = await run(postPasskeyOptions);
    if (options?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (options?.kind !== "result") return;
    if (options.result.step !== "passkey" || !options.result.passkeyOptions) {
      await goToStep(options.result);
      return;
    }
    let credential: Record<string, unknown>;
    setWaiting(true);
    prompt.current?.abort();
    const controller = new AbortController();
    prompt.current = controller;
    try {
      credential = await getPasskey(options.result.passkeyOptions, controller.signal);
    } catch (err) {
      if (controller.signal.aborted) return;
      const kind = err instanceof PasskeyError ? err.kind : "failed";
      setError(
        kind === "cancelled"
          ? PASSKEY_SCREEN.cancelled
          : kind === "unsupported"
            ? PASSKEY_SCREEN.unsupported
            : PASSKEY_SCREEN.failed,
      );
      setWaiting(false);
      return;
    }
    setWaiting(false);
    const outcome = await run(() => postPasskeySignin(credential));
    // The user switched method (or left) while this was in flight: ignore it.
    if (controller.signal.aborted) return;
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    if (outcome.result.error === "passkey_failed") return setError(PASSKEY_SCREEN.failed);
    // Verified: on to the emailed code.
    await goToStep(outcome.result);
  }

  async function handleUsePassword() {
    prompt.current?.abort();
    const outcome = await run(() => postSwitchMethod("password"));
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  // 3.11: lost or unavailable passkey. The password instead; after the code, a new passkey
  // that replaces the lost one is offered (3.12).
  async function handleCantUsePasskey() {
    prompt.current?.abort();
    const outcome = await run(postPasskeyLost);
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  async function handleDifferentEmail() {
    await cancel.mutateAsync().catch(() => undefined);
    await navigate({ to: "/login" });
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <Heading>{PASSKEY_SCREEN.title}</Heading>
          <Intro>{PASSKEY_SCREEN.signingInAs(maskedEmail)}</Intro>
        </div>
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Button
              fullWidth
              onClick={() => void handleUsePasskey()}
              aria-disabled={pending || waiting}
              aria-describedby="passkey-hint"
            >
              {waiting ? PASSKEY_SCREEN.waiting : PASSKEY_SCREEN.usePasskey}
            </Button>
            <p id="passkey-hint" className="text-slate-80 text-xs leading-4">
              {PASSKEY_SCREEN.hint}
            </p>
          </div>
          {waiting && (
            <p role="status" className="text-text-legal flex items-center gap-3 text-sm">
              <ProgressRing size={20} />
              {PASSKEY_SCREEN.waiting}
            </p>
          )}
          {error && <Alert>{error}</Alert>}
          <p className="flex justify-center">
            <TextButton
              chevron="right"
              onClick={() => void handleCantUsePasskey()}
              disabled={pending}
            >
              {PASSKEY_SCREEN.cantUsePasskey}
            </TextButton>
          </p>
          <Button
            fullWidth
            variant="secondary"
            onClick={() => void handleUsePassword()}
            aria-disabled={pending}
          >
            {PASSKEY_SCREEN.usePassword}
          </Button>
          <p className="text-slate text-sm leading-6">{PASSKEY_SCREEN.nextCode}</p>
        </div>
        <Divider />
        <p className="text-content-brand type-body-m flex flex-wrap items-center justify-center gap-x-2.5 font-medium">
          <span>{PASSKEY_SCREEN.notYou}</span>
          <TextButton
            chevron="right"
            onClick={() => void handleDifferentEmail()}
            disabled={cancel.isPending}
          >
            {PASSKEY_SCREEN.differentEmail}
          </TextButton>
        </p>
      </div>
    </SignInLayout>
  );
}
