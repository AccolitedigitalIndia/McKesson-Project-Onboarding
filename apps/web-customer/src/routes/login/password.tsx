import { createRoute, useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { PASSWORD_EXTRA, PASSWORD_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { useRequireStep } from "../../hooks/signin/useRequireStep";
import { useCancelSignin, useGoToStep, useSubmitPassword } from "../../hooks/signin/useSignin";
import { ApiError } from "../../services/onboardingApi";
import { postSwitchMethod } from "../../services/signinTransport";
import { Route as rootRoute } from "../__root";
import {
  Alert,
  Button,
  Divider,
  Heading,
  Intro,
  PasswordField,
  TextButton,
  TextLink,
} from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/password",
  component: PasswordScreen,
});

// 3.1 Sign In (Password) and 3.2 Wrong Password.
function PasswordScreen() {
  const { ready, maskedEmail, hasPasskey, lostPasskey } = useRequireStep("password");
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

  // Layout from Figma 1:1195 (no glow on this screen).
  return (
    <SignInLayout glow={false}>
      <div className="flex flex-col gap-6">
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void onSubmit();
          }}
          className="flex flex-col gap-6"
        >
          <div className="flex flex-col gap-2">
            <Heading>{PASSWORD_SCREEN.title}</Heading>
            <Intro>{PASSWORD_SCREEN.signingInAs(maskedEmail)}</Intro>
            {lostPasskey && (
              <p className="text-slate text-sm leading-6">{PASSWORD_EXTRA.lostPasskeyNote}</p>
            )}
          </div>
          <div className="flex flex-col gap-8">
            <div className="flex flex-col gap-4">
              <PasswordField
                ref={fieldRef}
                id="password"
                label={PASSWORD_SCREEN.passwordLabel}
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
              {error && <Alert id="password-error">{error}</Alert>}
            </div>
            <div className="flex flex-col gap-4">
              <Button fullWidth type="submit" aria-disabled={submit.isPending || !password}>
                {submit.isPending ? PASSWORD_SCREEN.submitting : PASSWORD_SCREEN.submit}
              </Button>
              {hasPasskey && (
                <Button fullWidth variant="secondary" onClick={() => void handlePasskeyInstead()}>
                  {PASSWORD_EXTRA.usePasskey}
                </Button>
              )}
              <p className="flex justify-center">
                <TextLink variant="secondary" chevron="right" to="/forgot-password">
                  {PASSWORD_SCREEN.forgotPassword}
                </TextLink>
              </p>
            </div>
          </div>
        </form>
        <Divider />
        <p className="text-content-brand type-body-m flex flex-wrap items-center justify-center gap-x-2.5 font-medium">
          <span>{PASSWORD_SCREEN.notYou}</span>
          <TextButton
            chevron="right"
            onClick={() => void handleDifferentEmail()}
            disabled={cancel.isPending}
          >
            {PASSWORD_SCREEN.differentEmail}
          </TextButton>
        </p>
      </div>
    </SignInLayout>
  );
}
