import type { SigninStepResponse } from "@lasso/api-types";
import { useRef, useState } from "react";
import { CREATE_PASSWORD_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useStepAction } from "../../hooks/signin/useStepAction";
import { meetsAllRules, PasswordRules } from "./PasswordRules";
import { PasswordField, SignInAlert, SignInButton } from "./controls";

interface NewPasswordFormProps {
  labels: {
    passwordLabel: string;
    passwordPlaceholder: string;
    confirmLabel: string;
    confirmPlaceholder: string;
    submit: string;
  };
  submit: (password: string) => Promise<SigninStepResponse>;
  showLabel: string;
  hideLabel: string;
}

// 2.8 Create Your Password and 3.8 Set a New Password: new + confirm, with
// the live rule checklist. The server (identity provider) has the final say.
export function NewPasswordForm({ labels, submit, showLabel, hideLabel }: NewPasswordFormProps) {
  const { run, pending, goToStep } = useStepAction();
  const fieldRef = useRef<HTMLInputElement>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [serverFailed, setServerFailed] = useState<string[]>([]);

  async function onSubmit() {
    setError(null);
    if (!meetsAllRules(password)) {
      setError(CREATE_PASSWORD_SCREEN.policy);
      fieldRef.current?.focus();
      return;
    }
    if (password !== confirm) {
      setError(CREATE_PASSWORD_SCREEN.mismatch);
      return;
    }
    const outcome = await run(() => submit(password));
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    const r = outcome.result;
    if (r.error === "password_policy") {
      setServerFailed(r.failedRules ?? []);
      setError(CREATE_PASSWORD_SCREEN.policy);
      fieldRef.current?.focus();
      return;
    }
    // Do not keep the new password in memory once it is set.
    setPassword("");
    setConfirm("");
    await goToStep(r);
  }

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit();
      }}
      className="flex flex-col gap-5"
    >
      <PasswordField
        ref={fieldRef}
        id="new-password"
        label={labels.passwordLabel}
        placeholder={labels.passwordPlaceholder}
        autoComplete="new-password"
        autoFocus
        required
        value={password}
        onChange={(e) => {
          setPassword(e.target.value);
          setServerFailed([]);
        }}
        invalid={Boolean(error) && error !== CREATE_PASSWORD_SCREEN.mismatch}
        aria-describedby={
          error && error !== CREATE_PASSWORD_SCREEN.mismatch
            ? "new-password-error password-rules"
            : "password-rules"
        }
        showLabel={showLabel}
        hideLabel={hideLabel}
      />
      <PasswordField
        id="confirm-password"
        label={labels.confirmLabel}
        placeholder={labels.confirmPlaceholder}
        autoComplete="new-password"
        required
        value={confirm}
        onChange={(e) => setConfirm(e.target.value)}
        invalid={error === CREATE_PASSWORD_SCREEN.mismatch}
        aria-describedby={
          error === CREATE_PASSWORD_SCREEN.mismatch ? "new-password-error" : undefined
        }
        showLabel={showLabel}
        hideLabel={hideLabel}
      />
      <PasswordRules id="password-rules" password={password} serverFailed={serverFailed} />
      {error && <SignInAlert id="new-password-error">{error}</SignInAlert>}
      <SignInButton type="submit" aria-disabled={pending}>
        {labels.submit}
      </SignInButton>
    </form>
  );
}
