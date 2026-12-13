import { SigninIdentifyRequestSchema, WEB_ENV } from "@mckesson/api-types";
import { createRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { CodeStep } from "../components/signin/CodeStep";
import { NewPasswordForm } from "../components/signin/NewPasswordForm";
import {
  EMAIL_SCREEN,
  FORGOT_PASSWORD_SCREEN,
  PASSWORD_SCREEN,
  PASSWORD_UPDATED_SCREEN,
  RATE_LIMITED,
  RESET_CODE_SCREEN,
  RESET_EXPIRED_SCREEN,
  RESET_SENT_SCREEN,
  SET_NEW_PASSWORD_SCREEN,
} from "../content/signinCopy";
import { useRequireStep } from "../hooks/signin/useRequireStep";
import { useStepAction } from "../hooks/signin/useStepAction";
import {
  postRecoveryCode,
  postRecoveryPassword,
  postRecoveryResend,
  postRecoveryStart,
  postRecoveryToken,
} from "../services/signinTransport";
import { Route as rootRoute } from "./__root";
import {
  Alert,
  Button,
  Heading,
  Intro,
  ProgressRing,
  StatusMessage,
  TextButton,
  TextField,
} from "@mckesson/ui";
import { SignInLayout } from "../components/signin/SignInLayout";

type ResetRequestError = "invalid_email" | "not_found" | "rate_limited";

// Shared by 3.6 and 3.9: one email field that asks for a reset link.
function ResetRequestForm({
  emailLabel,
  submitLabel,
}: {
  emailLabel: string;
  submitLabel: string;
}) {
  const { run, pending, goToStep } = useStepAction();
  const [email, setEmail] = useState("");
  const [error, setError] = useState<ResetRequestError | null>(null);

  async function onSubmit() {
    setError(null);
    if (!SigninIdentifyRequestSchema.shape.email.safeParse(email.trim()).success) {
      return setError("invalid_email");
    }
    // 422: the backend refused the address (for example a reserved domain such as .invalid that
    // the check above accepts): say so next to the field, not on the failure page.
    const outcome = await run(() => postRecoveryStart(email.trim()), [422]);
    if (outcome?.kind === "inline") return setError("invalid_email");
    if (outcome?.kind === "rate_limited") return setError("rate_limited");
    if (outcome?.kind === "result") {
      // No active account for that address (this includes an invited person who has not activated
      // yet): say so next to the field, the page used to stay silent. The sign-in page shows a
      // full not-found screen for the same answer; here the person is already on a form that asks
      // for the address, so the message sits beside it.
      if (outcome.result.step === "not_found") return setError("not_found");
      await goToStep(outcome.result);
    }
  }

  // The copy for each error. The first two belong to the email field; the rate limit is an alert
  // above the button.
  const fieldText =
    error === "invalid_email"
      ? EMAIL_SCREEN.invalidEmail
      : error === "not_found"
        ? FORGOT_PASSWORD_SCREEN.notFound
        : undefined;

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit();
      }}
      className="flex flex-col gap-5"
    >
      <TextField
        id="reset-email"
        label={emailLabel}
        type="email"
        autoComplete="username"
        autoFocus
        placeholder={EMAIL_SCREEN.emailPlaceholder}
        value={email}
        onChange={(e) => {
          setEmail(e.target.value);
          if (error === "not_found") setError(null);
        }}
        errorText={fieldText}
      />
      {error === "rate_limited" && <Alert>{RATE_LIMITED}</Alert>}
      <Button fullWidth type="submit" aria-disabled={pending}>
        {submitLabel}
      </Button>
    </form>
  );
}

// 3.6 Forgot Password
export const ForgotPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/forgot-password",
  component: function ForgotPasswordScreen() {
    const navigate = useNavigate();
    return (
      <SignInLayout>
        <div className="flex flex-col gap-5">
          <Heading>{FORGOT_PASSWORD_SCREEN.title}</Heading>
          <Intro>{FORGOT_PASSWORD_SCREEN.body}</Intro>
          <ResetRequestForm
            emailLabel={FORGOT_PASSWORD_SCREEN.emailLabel}
            submitLabel={FORGOT_PASSWORD_SCREEN.submit}
          />
          <p className="text-sm leading-6">
            <TextButton onClick={() => void navigate({ to: "/login" })}>
              {FORGOT_PASSWORD_SCREEN.back}
            </TextButton>
          </p>
        </div>
      </SignInLayout>
    );
  },
});

// 3.7 Reset Link Sent
export const ResetSentRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/forgot-password/sent",
  component: function ResetSentRoutePicker() {
    // Okta emails a code under okta_js (entered here); the gateway transport emails a link.
    return WEB_ENV.signinTransport === "okta_js" ? (
      <CodeStep
        step="reset_sent"
        title={RESET_CODE_SCREEN.title}
        intro={RESET_CODE_SCREEN.sentTo}
        submitLabel={RESET_CODE_SCREEN.submit}
        submit={postRecoveryCode}
        resend={postRecoveryResend}
      />
    ) : (
      <ResetSentScreen />
    );
  },
});

function ResetSentScreen() {
  const { ready } = useResetSentState();
  const { run, pending } = useStepAction();
  const navigate = useNavigate();
  const [status, setStatus] = useState<string | null>(null);

  async function resend() {
    setStatus(null);
    const outcome = await run(postRecoveryResend);
    if (outcome?.kind === "rate_limited") return setStatus(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    const r = outcome.result;
    if (r.error === "resend_too_soon") {
      return setStatus(RESET_SENT_SCREEN.tooSoon(r.retryAfterSeconds ?? 30));
    }
    setStatus(RESET_SENT_SCREEN.resent);
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <Heading>{RESET_SENT_SCREEN.title}</Heading>
        <Intro>{RESET_SENT_SCREEN.body}</Intro>
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{RESET_SENT_SCREEN.resendPrefix}</span>
          <TextButton onClick={() => void resend()} aria-disabled={pending}>
            {RESET_SENT_SCREEN.resend}
          </TextButton>
        </p>
        {status && <StatusMessage>{status}</StatusMessage>}
        <Button fullWidth onClick={() => void navigate({ to: "/login" })}>
          {RESET_SENT_SCREEN.back}
        </Button>
      </div>
    </SignInLayout>
  );
}

function useResetSentState() {
  const { ready } = useRequireStep("reset_sent");
  return { ready };
}

// Entry: /reset-password?token=... (the reset email's link)
export const ResetPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/reset-password",
  validateSearch: (search: Record<string, unknown>): { token?: string } => ({
    token:
      typeof search.token === "string" && search.token.length <= 512 ? search.token : undefined,
  }),
  component: function ResetPasswordEntry() {
    const { token } = ResetPasswordRoute.useSearch();
    const { run, goToStep } = useStepAction();
    const navigate = useNavigate();
    const opened = useRef(false);

    useEffect(() => {
      if (opened.current) return; // open the link once
      opened.current = true;
      // Token out of the address bar, through the router (no Referer either).
      void navigate({ to: "/reset-password", search: {}, replace: true });
      if (!token) {
        void navigate({ to: "/reset-password/expired", replace: true });
        return;
      }
      void (async () => {
        const outcome = await run(() => postRecoveryToken(token));
        if (outcome?.kind === "result") {
          await goToStep(outcome.result, { replace: true });
        } else if (outcome?.kind === "rate_limited") {
          await navigate({ to: "/login/error", search: { ref: undefined }, replace: true });
        } else {
          await navigate({ to: "/reset-password/expired", replace: true });
        }
      })();
    }, [token, run, goToStep, navigate]);

    return (
      <SignInLayout>
        <p role="status" className="text-slate flex items-center gap-3 text-sm">
          <ProgressRing size={24} />
          {PASSWORD_SCREEN.submitting}
        </p>
      </SignInLayout>
    );
  },
});

// 3.8 Set a New Password
export const NewPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/reset-password/new",
  component: function SetNewPasswordScreen() {
    const { ready } = useRequireStep("set_new_password");
    if (!ready) return <SignInLayout>{null}</SignInLayout>;
    return (
      <SignInLayout>
        <div className="flex flex-col gap-5">
          <Heading>{SET_NEW_PASSWORD_SCREEN.title}</Heading>
          <Intro>{SET_NEW_PASSWORD_SCREEN.body}</Intro>
          <NewPasswordForm
            labels={SET_NEW_PASSWORD_SCREEN}
            submit={postRecoveryPassword}
            showLabel={PASSWORD_SCREEN.show}
            hideLabel={PASSWORD_SCREEN.hide}
          />
        </div>
      </SignInLayout>
    );
  },
});

// 3.9 Reset Link Expired
export const ResetExpiredRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/reset-password/expired",
  component: function ResetExpiredScreen() {
    return (
      <SignInLayout>
        <div className="flex flex-col gap-5">
          <Heading>{RESET_EXPIRED_SCREEN.title}</Heading>
          <Intro>{RESET_EXPIRED_SCREEN.body}</Intro>
          <ResetRequestForm
            emailLabel={RESET_EXPIRED_SCREEN.emailLabel}
            submitLabel={RESET_EXPIRED_SCREEN.submit}
          />
        </div>
      </SignInLayout>
    );
  },
});

// 3.10 Password Updated
export const PasswordUpdatedRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/reset-password/done",
  component: function PasswordUpdatedScreen() {
    const navigate = useNavigate();
    return (
      <SignInLayout>
        <div className="flex flex-col gap-5">
          <Heading>{PASSWORD_UPDATED_SCREEN.title}</Heading>
          <Intro>{PASSWORD_UPDATED_SCREEN.body}</Intro>
          <Button fullWidth onClick={() => void navigate({ to: "/login" })}>
            {PASSWORD_UPDATED_SCREEN.signIn}
          </Button>
        </div>
      </SignInLayout>
    );
  },
});

export const recoveryRoutes = [
  ForgotPasswordRoute,
  ResetSentRoute,
  ResetPasswordRoute,
  NewPasswordRoute,
  ResetExpiredRoute,
  PasswordUpdatedRoute,
];
