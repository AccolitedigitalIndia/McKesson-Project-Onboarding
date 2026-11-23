import { createRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { Spinner } from "../../components/app/Spinner";
import { SignInLayout } from "../../components/signin/SignInLayout";
import {
  SignInAlert,
  SignInButton,
  SignInHeading,
  SignInIntro,
  TextButton,
} from "../../components/signin/controls";
import { PASSKEY_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useCancelSignin } from "../../hooks/signin/useSignin";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { getPasskey, PasskeyError } from "../../lib/webauthn";
import { postPasskeyOptions, postPasskeySignin, postSwitchMethod } from "../../services/signinApi";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/passkey",
  component: PasskeySigninScreen,
});

// 3.3 Sign In (Passkey). A passkey replaces the password and the email code.
function PasskeySigninScreen() {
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
    setWaiting(false);
    if (outcome.result.error === "passkey_failed") return setError(PASSKEY_SCREEN.failed);
    await goToStep(outcome.result);
  }

  async function handleUsePassword() {
    prompt.current?.abort();
    const outcome = await run(() => postSwitchMethod("password"));
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  async function handleDifferentEmail() {
    await cancel.mutateAsync().catch(() => undefined);
    await navigate({ to: "/login" });
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <SignInHeading>{PASSKEY_SCREEN.title}</SignInHeading>
        <SignInIntro>{PASSKEY_SCREEN.signingInAs(maskedEmail)}</SignInIntro>
        <div className="flex flex-col gap-1.5">
          <SignInButton onClick={() => void handleUsePasskey()} aria-disabled={pending || waiting}>
            {waiting ? PASSKEY_SCREEN.waiting : PASSKEY_SCREEN.usePasskey}
          </SignInButton>
          <p className="text-slate-80 text-xs leading-4">{PASSKEY_SCREEN.hint}</p>
        </div>
        {waiting && (
          <p role="status" className="text-text-legal flex items-center gap-3 text-sm">
            <Spinner size={20} />
            {PASSKEY_SCREEN.waiting}
          </p>
        )}
        {error && <SignInAlert>{error}</SignInAlert>}
        <hr className="border-border-light" />
        <div className="flex flex-col gap-2">
          <p className="text-slate text-xs leading-4">{PASSKEY_SCREEN.otherMethods}</p>
          <button
            type="button"
            onClick={() => void handleUsePassword()}
            className="border-border-light hover:bg-signin-bg focus-visible:ring-primary flex w-full cursor-pointer items-center justify-between rounded-lg border px-4 py-3 text-left focus-visible:outline-none focus-visible:ring-2"
          >
            <span className="flex flex-col">
              <span className="text-slate text-sm font-medium">{PASSKEY_SCREEN.usePassword}</span>
              <span className="text-slate-80 text-xs">{PASSKEY_SCREEN.usePasswordHint}</span>
            </span>
            <span aria-hidden="true" className="text-slate text-lg">
              ›
            </span>
          </button>
          {/* "I can't use my sign-in method" (3.11 / 3.12) is out of scope for now. */}
        </div>
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{PASSKEY_SCREEN.notYou}</span>
          <TextButton onClick={() => void handleDifferentEmail()}>
            {PASSKEY_SCREEN.differentEmail}
          </TextButton>
        </p>
      </div>
    </SignInLayout>
  );
}
