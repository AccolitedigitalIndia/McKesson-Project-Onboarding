import { createRoute } from "@tanstack/react-router";
import { useState } from "react";
import { DevLinkNote } from "../../components/signin/DevLinkNote";
import { OptionalLink } from "../../components/signin/OptionalLink";
import { SignInLayout } from "../../components/signin/SignInLayout";
import {
  SignInAlert,
  SignInButton,
  SignInHeading,
  SignInIntro,
  SignInStatus,
} from "../../components/signin/controls";
import { INVITATION_SENT, NOT_ACTIVATED_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { postResendInvitation } from "../../services/signinApi";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/not-activated",
  component: NotActivatedScreen,
});

// 3.16 Account Not Activated.
function NotActivatedScreen() {
  const { ready } = useRequireStep("not_activated");
  const { run, pending, goToStep } = useStepAction();
  const [sent, setSent] = useState<{ devLink?: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function resend() {
    setError(null);
    const outcome = await run(postResendInvitation);
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    if (outcome.result.step === "invitation_sent") {
      setSent({ devLink: outcome.result.devLink });
      return;
    }
    await goToStep(outcome.result);
  }

  if (!ready && !sent) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <SignInHeading>{NOT_ACTIVATED_SCREEN.title}</SignInHeading>
        <SignInIntro>{NOT_ACTIVATED_SCREEN.body}</SignInIntro>
        {sent ? (
          <>
            <SignInStatus>{INVITATION_SENT}</SignInStatus>
            <DevLinkNote href={sent.devLink} />
          </>
        ) : (
          <SignInButton onClick={() => void resend()} aria-disabled={pending}>
            {NOT_ACTIVATED_SCREEN.resend}
          </SignInButton>
        )}
        {error && <SignInAlert>{error}</SignInAlert>}
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{NOT_ACTIVATED_SCREEN.helpPrefix}</span>
          <OptionalLink href={SIGNIN_LINKS.support} arrow>
            {NOT_ACTIVATED_SCREEN.contactSupport}
          </OptionalLink>
        </p>
      </div>
    </SignInLayout>
  );
}
