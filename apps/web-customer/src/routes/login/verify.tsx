import { createRoute } from "@tanstack/react-router";
import { useState } from "react";
import { CodeInput } from "../../components/signin/CodeInput";
import { SignInLayout } from "../../components/signin/SignInLayout";
import {
  SignInAlert,
  SignInButton,
  SignInHeading,
  SignInIntro,
  SignInStatus,
  TextButton,
} from "../../components/signin/controls";
import { CODE_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useGoToStep, useResendCode, useSubmitCode } from "../../hooks/signin/useSignin";
import { ApiError } from "../../services/onboardingApi";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/verify",
  component: VerifyScreen,
});

// 3.4 Enter Verification Code (MFA). Only reachable after the password.
function VerifyScreen() {
  const { ready, maskedEmail } = useRequireStep("code");
  const submit = useSubmitCode();
  const resend = useResendCode();
  const { goToStep, recover } = useGoToStep();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  // Bumped whenever focus should return to the first box.
  const [focusToken, setFocusToken] = useState(0);
  const refocus = () => setFocusToken((n) => n + 1);

  async function onSubmit() {
    if (submit.isPending) return;
    setStatus(null);
    if (code.length !== 6) {
      setError(CODE_SCREEN.incomplete);
      refocus();
      return;
    }
    setError(null);
    let result;
    try {
      result = await submit.mutateAsync(code);
    } catch (err) {
      setCode("");
      if (err instanceof ApiError && err.status === 429) {
        setError(RATE_LIMITED);
        refocus();
        return;
      }
      await recover();
      return;
    } finally {
      submit.reset(); // drop the code from the mutation cache
    }
    setCode("");
    if (result.step === "code" && result.error === "invalid_code") {
      setError(CODE_SCREEN.wrongCode(result.attempt ?? 1, result.maxAttempts ?? 3));
      refocus();
      return;
    }
    if (result.step === "code" && result.error === "code_expired") {
      setError(CODE_SCREEN.expired);
      refocus();
      return;
    }
    await goToStep(result);
  }

  async function onResend() {
    if (resend.isPending) return;
    setError(null);
    setStatus(null);
    let result;
    try {
      result = await resend.mutateAsync();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setError(RATE_LIMITED);
        return;
      }
      await recover();
      return;
    }
    if (result.step !== "code") {
      await goToStep(result);
    } else if (result.error === "resend_too_soon") {
      setStatus(CODE_SCREEN.resendTooSoon(result.retryAfterSeconds ?? 30));
    } else {
      setStatus(CODE_SCREEN.resent);
    }
    refocus();
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void onSubmit();
        }}
        className="flex flex-col gap-5"
      >
        <SignInHeading>{CODE_SCREEN.title}</SignInHeading>
        <SignInIntro>{CODE_SCREEN.sentTo(maskedEmail)}</SignInIntro>
        <CodeInput
          value={code}
          onChange={(v) => {
            setCode(v);
            if (error) setError(null);
          }}
          label={CODE_SCREEN.codeLabel}
          digitLabel={CODE_SCREEN.digitLabel}
          invalid={Boolean(error)}
          describedBy={error ? "code-error" : undefined}
          busy={submit.isPending}
          focusToken={focusToken}
        />
        {error && <SignInAlert id="code-error">{error}</SignInAlert>}
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{CODE_SCREEN.resendPrefix}</span>
          <TextButton onClick={() => void onResend()} aria-disabled={resend.isPending}>
            {CODE_SCREEN.resend}
          </TextButton>
        </p>
        {status && <SignInStatus>{status}</SignInStatus>}
        <SignInButton type="submit" aria-disabled={submit.isPending}>
          {submit.isPending ? CODE_SCREEN.submitting : CODE_SCREEN.submit}
        </SignInButton>
      </form>
    </SignInLayout>
  );
}
