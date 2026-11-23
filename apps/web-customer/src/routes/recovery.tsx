import { SigninIdentifyRequestSchema, type SigninStepResponse } from "@lasso/api-types";
import { useQueryClient } from "@tanstack/react-query";
import { createRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { Spinner } from "../components/app/Spinner";
import { DevLinkNote } from "../components/signin/DevLinkNote";
import { NewPasswordForm } from "../components/signin/NewPasswordForm";
import { SignInLayout } from "../components/signin/SignInLayout";
import {
  SignInAlert,
  SignInButton,
  SignInField,
  SignInHeading,
  SignInIntro,
  SignInStatus,
  TextButton,
} from "../components/signin/controls";
import {
  EMAIL_SCREEN,
  FORGOT_PASSWORD_SCREEN,
  PASSWORD_SCREEN,
  PASSWORD_UPDATED_SCREEN,
  RATE_LIMITED,
  RESET_EXPIRED_SCREEN,
  RESET_SENT_SCREEN,
  SET_NEW_PASSWORD_SCREEN,
} from "../content/signinCopy";
import { useRequireStep } from "../hooks/signin/useRequireStep";
import { SIGNIN_STATE_KEY } from "../hooks/signin/useSignin";
import { useStepAction } from "../hooks/signin/useStepAction";
import {
  postRecoveryPassword,
  postRecoveryResend,
  postRecoveryStart,
  postRecoveryToken,
} from "../services/signinApi";
import { Route as rootRoute } from "./__root";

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
  const [error, setError] = useState<string | null>(null);

  async function onSubmit() {
    setError(null);
    if (!SigninIdentifyRequestSchema.shape.email.safeParse(email.trim()).success) {
      return setError(EMAIL_SCREEN.invalidEmail);
    }
    const outcome = await run(() => postRecoveryStart(email.trim()));
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind === "result") await goToStep(outcome.result);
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
      <SignInField
        id="reset-email"
        label={emailLabel}
        type="email"
        autoComplete="username"
        autoFocus
        placeholder={EMAIL_SCREEN.emailPlaceholder}
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        errorText={error === EMAIL_SCREEN.invalidEmail ? error : undefined}
      />
      {error && error !== EMAIL_SCREEN.invalidEmail && <SignInAlert>{error}</SignInAlert>}
      <SignInButton type="submit" aria-disabled={pending}>
        {submitLabel}
      </SignInButton>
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
          <SignInHeading>{FORGOT_PASSWORD_SCREEN.title}</SignInHeading>
          <SignInIntro>{FORGOT_PASSWORD_SCREEN.body}</SignInIntro>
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
  component: function ResetSentScreen() {
    const { ready, devLink } = useResetSentState();
    const { run, pending } = useStepAction();
    const navigate = useNavigate();
    const [status, setStatus] = useState<string | null>(null);
    const [link, setLink] = useState<string | null | undefined>(null);

    async function resend() {
      setStatus(null);
      const outcome = await run(postRecoveryResend);
      if (outcome?.kind === "rate_limited") return setStatus(RATE_LIMITED);
      if (outcome?.kind !== "result") return;
      const r = outcome.result;
      if (r.error === "resend_too_soon") {
        return setStatus(RESET_SENT_SCREEN.tooSoon(r.retryAfterSeconds ?? 30));
      }
      setLink(r.devLink);
      setStatus(RESET_SENT_SCREEN.resent);
    }

    if (!ready) return <SignInLayout>{null}</SignInLayout>;

    return (
      <SignInLayout>
        <div className="flex flex-col gap-5">
          <SignInHeading>{RESET_SENT_SCREEN.title}</SignInHeading>
          <SignInIntro>{RESET_SENT_SCREEN.body}</SignInIntro>
          <DevLinkNote href={link ?? devLink} />
          <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
            <span>{RESET_SENT_SCREEN.resendPrefix}</span>
            <TextButton onClick={() => void resend()} aria-disabled={pending}>
              {RESET_SENT_SCREEN.resend}
            </TextButton>
          </p>
          {status && <SignInStatus>{status}</SignInStatus>}
          <SignInButton onClick={() => void navigate({ to: "/login" })}>
            {RESET_SENT_SCREEN.back}
          </SignInButton>
        </div>
      </SignInLayout>
    );
  },
});

// LOCAL DEV ONLY: the dev link arrives with the first answer only; read it
// once, before useRequireStep refreshes the state from the server.
function useResetSentState() {
  const queryClient = useQueryClient();
  const [devLink] = useState(
    () => queryClient.getQueryData<SigninStepResponse>(SIGNIN_STATE_KEY)?.devLink,
  );
  const { ready } = useRequireStep("reset_sent");
  return { ready, devLink };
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
          <Spinner size={24} />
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
          <SignInHeading>{SET_NEW_PASSWORD_SCREEN.title}</SignInHeading>
          <SignInIntro>{SET_NEW_PASSWORD_SCREEN.body}</SignInIntro>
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
          <SignInHeading>{RESET_EXPIRED_SCREEN.title}</SignInHeading>
          <SignInIntro>{RESET_EXPIRED_SCREEN.body}</SignInIntro>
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
          <SignInHeading>{PASSWORD_UPDATED_SCREEN.title}</SignInHeading>
          <SignInIntro>{PASSWORD_UPDATED_SCREEN.body}</SignInIntro>
          <SignInButton onClick={() => void navigate({ to: "/login" })}>
            {PASSWORD_UPDATED_SCREEN.signIn}
          </SignInButton>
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
