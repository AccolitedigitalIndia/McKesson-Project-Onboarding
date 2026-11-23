import { createRoute, Link, useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { SignInLayout } from "../../components/signin/SignInLayout";
import {
  PasswordField,
  SignInAlert,
  SignInButton,
  SignInHeading,
  SignInIntro,
  TextButton,
} from "../../components/signin/controls";
import { PASSWORD_EXTRA, PASSWORD_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useCancelSignin, useGoToStep, useSubmitPassword } from "../../hooks/signin/useSignin";
import { ApiError } from "../../services/onboardingApi";
import { postSwitchMethod } from "../../services/signinApi";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/password",
  component: PasswordScreen,
});

// 3.1 Sign In (Password) and 3.2 Wrong Password.
function PasswordScreen() {
  const { ready, maskedEmail, hasPasskey } = useRequireStep("password");
  const submit = useSubmitPassword();
  const cancel = useCancelSignin();
  const { goToStep, recover } = useGoToStep();
  const navigate = useNavigate();
  const fieldRef = useRef<HTMLInputElement>(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function onSubmit() {
    if (!password || submit.isPending) return;
    setError(null);
    let result;
    try {
      result = await submit.mutateAsync(password);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setError(RATE_LIMITED);
        fieldRef.current?.focus();
        return;
      }
      setPassword("");
      await recover();
      return;
    } finally {
      submit.reset(); // drop the password from the mutation cache
    }
    // Never keep a submitted password in the field or in memory.
    setPassword("");
    if (result.step === "password" && result.error === "invalid_password") {
      setError(PASSWORD_SCREEN.wrongPassword);
      fieldRef.current?.focus();
      return;
    }
    await goToStep(result);
  }

  async function handlePasskeyInstead() {
    try {
      await goToStep(await postSwitchMethod("passkey"));
    } catch {
      await recover();
    }
  }

  async function handleDifferentEmail() {
    await cancel.mutateAsync().catch(() => undefined);
    await navigate({ to: "/login" });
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
        <SignInHeading>{PASSWORD_SCREEN.title}</SignInHeading>
        <SignInIntro>{PASSWORD_SCREEN.signingInAs(maskedEmail)}</SignInIntro>
        <PasswordField
          ref={fieldRef}
          id="password"
          label={PASSWORD_SCREEN.passwordLabel}
          placeholder={PASSWORD_SCREEN.passwordPlaceholder}
          autoComplete="current-password"
          autoFocus
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          invalid={Boolean(error)}
          aria-describedby={error ? "password-error" : undefined}
          showLabel={PASSWORD_SCREEN.show}
          hideLabel={PASSWORD_SCREEN.hide}
        />
        {error && <SignInAlert id="password-error">{error}</SignInAlert>}
        <p className="text-sm leading-6">
          <Link
            to="/forgot-password"
            className="text-primary hover:text-primary-hover focus-visible:ring-primary rounded-sm font-medium focus-visible:outline-none focus-visible:ring-2"
          >
            {PASSWORD_SCREEN.forgotPassword}
          </Link>
        </p>
        <SignInButton type="submit" aria-disabled={submit.isPending || !password}>
          {submit.isPending ? PASSWORD_SCREEN.submitting : PASSWORD_SCREEN.submit}
        </SignInButton>
        {hasPasskey && (
          <SignInButton variant="secondary" onClick={() => void handlePasskeyInstead()}>
            {PASSWORD_EXTRA.usePasskey}
          </SignInButton>
        )}
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{PASSWORD_SCREEN.notYou}</span>
          <TextButton onClick={() => void handleDifferentEmail()} disabled={cancel.isPending}>
            {PASSWORD_SCREEN.differentEmail}
          </TextButton>
        </p>
      </form>
    </SignInLayout>
  );
}
