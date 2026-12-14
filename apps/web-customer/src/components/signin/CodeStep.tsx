import type { SigninStep, SigninStepResponse } from "@mckesson/api-types";
import { useState } from "react";
import { CODE_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { CodeForm, type CodeError } from "./CodeForm";
import { SignInLayout } from "./SignInLayout";

interface CodeStepProps {
  step: SigninStep;
  stepLabel?: string;
  title: string;
  intro: (masked: string) => string;
  submitLabel: string;
  submit: (code: string) => Promise<SigninStepResponse>;
  resend: () => Promise<SigninStepResponse>;
  showLegalLine?: boolean;
}

// A 6-digit emailed-code screen: 2.9 (step 3 of 3 of activation, verify your
// email). Wrong codes show "Attempt n of 3"; the server ends the attempt after
// the last one (2.4 for the invitation, 3.14 for the second step).
export function CodeStep({
  step,
  stepLabel,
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
  const [error, setError] = useState<CodeError | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [focusToken, setFocusToken] = useState(0);
  const refocus = () => setFocusToken((n) => n + 1);

  async function onSubmit() {
    setStatus(null);
    if (code.length !== 6) {
      setError({ text: CODE_SCREEN.incomplete });
      refocus();
      return;
    }
    setError(null);
    const outcome = await run(() => submit(code));
    if (outcome === null) return; // another submit is already in flight
    setCode("");
    if (outcome?.kind === "rate_limited") {
      setError({ text: RATE_LIMITED });
      refocus();
      return;
    }
    if (outcome?.kind !== "result") return;
    const r = outcome.result;
    if (r.step === step && r.error === "invalid_code") {
      setError({
        title: CODE_SCREEN.wrongCodeTitle,
        text: CODE_SCREEN.wrongCode(r.attempt ?? 1, r.maxAttempts ?? 3),
      });
      refocus();
      return;
    }
    await goToStep(r);
  }

  async function onResend() {
    setError(null);
    setStatus(null);
    const outcome = await run(resend);
    if (outcome?.kind === "rate_limited") return setError({ text: RATE_LIMITED });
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
      <CodeForm
        stepLabel={stepLabel}
        title={title}
        intro={intro(maskedEmail)}
        code={code}
        onCodeChange={(v) => {
          setCode(v);
          if (error) setError(null);
        }}
        error={error}
        status={status}
        submitting={pending}
        resending={pending}
        submitLabel={submitLabel}
        onSubmit={() => void onSubmit()}
        onResend={() => void onResend()}
        focusToken={focusToken}
      />
    </SignInLayout>
  );
}
