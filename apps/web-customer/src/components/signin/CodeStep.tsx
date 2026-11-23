import type { SigninStep, SigninStepResponse } from "@lasso/api-types";
import { useState } from "react";
import { CODE_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { CodeInput } from "./CodeInput";
import { SignInLayout } from "./SignInLayout";
import {
  SignInAlert,
  SignInButton,
  SignInHeading,
  SignInIntro,
  SignInStatus,
  TextButton,
} from "./controls";

interface CodeStepProps {
  step: SigninStep;
  title: string;
  intro: (masked: string) => string;
  submitLabel: string;
  submit: (code: string) => Promise<SigninStepResponse>;
  resend: () => Promise<SigninStepResponse>;
  showLegalLine?: boolean;
}

// A 6-digit emailed-code screen: 2.2/2.3 (verify your email) and 2.9 (second
// step). Wrong codes show "Attempt n of 3"; the server ends the attempt after
// the last one (2.4 for the invitation, 3.14 for the second step).
export function CodeStep({
  step,
  title,
  intro,
  submitLabel,
  submit,
  resend,
  showLegalLine = false,
}: CodeStepProps) {
  const { ready, maskedEmail } = useRequireStep(step);
  const { run, pending, goToStep } = useStepAction();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [focusToken, setFocusToken] = useState(0);
  const refocus = () => setFocusToken((n) => n + 1);

  async function onSubmit() {
    setStatus(null);
    if (code.length !== 6) {
      setError(CODE_SCREEN.incomplete);
      refocus();
      return;
    }
    setError(null);
    const outcome = await run(() => submit(code));
    if (outcome === null) return; // another submit is already in flight
    setCode("");
    if (outcome?.kind === "rate_limited") {
      setError(RATE_LIMITED);
      refocus();
      return;
    }
    if (outcome?.kind !== "result") return;
    const r = outcome.result;
    if (r.step === step && r.error === "invalid_code") {
      setError(CODE_SCREEN.wrongCode(r.attempt ?? 1, r.maxAttempts ?? 3));
      refocus();
      return;
    }
    await goToStep(r);
  }

  async function onResend() {
    setError(null);
    setStatus(null);
    const outcome = await run(resend);
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    const r = outcome.result;
    if (r.step !== step) return void goToStep(r);
    setStatus(
      r.error === "resend_too_soon"
        ? CODE_SCREEN.resendTooSoon(r.retryAfterSeconds ?? 30)
        : CODE_SCREEN.resent,
    );
    refocus();
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout showLegalLine={showLegalLine}>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void onSubmit();
        }}
        className="flex flex-col gap-5"
      >
        <SignInHeading>{title}</SignInHeading>
        <SignInIntro>{intro(maskedEmail)}</SignInIntro>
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
          busy={pending}
          focusToken={focusToken}
        />
        {error && <SignInAlert id="code-error">{error}</SignInAlert>}
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{CODE_SCREEN.resendPrefix}</span>
          <TextButton onClick={() => void onResend()} aria-disabled={pending}>
            {CODE_SCREEN.resend}
          </TextButton>
        </p>
        {status && <SignInStatus>{status}</SignInStatus>}
        <SignInButton type="submit" aria-disabled={pending}>
          {pending ? CODE_SCREEN.submitting : submitLabel}
        </SignInButton>
      </form>
    </SignInLayout>
  );
}
