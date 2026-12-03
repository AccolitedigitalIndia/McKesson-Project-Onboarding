import { createRoute, Link, redirect, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { CodeStep } from "../components/signin/CodeStep";
import { DevLinkNote } from "../components/signin/DevLinkNote";
import { NewPasswordForm } from "../components/signin/NewPasswordForm";
import {
  ACCOUNT_READY_SCREEN,
  ACTIVATION_STEPS,
  CREATE_PASSKEY_SCREEN,
  CREATE_PASSWORD_SCREEN,
  ENROLL_MFA_SCREEN,
  EXISTING_ACCOUNT_SCREEN,
  EXPIRED_INVITATION_SCREEN,
  INVITATION_SENT,
  PASSWORD_SCREEN,
  RATE_LIMITED,
  VERIFICATION_LOCKED_SCREEN,
  EMAIL_SCREEN,
  LINK_UNAVAILABLE,
} from "../content/signinCopy";
import { SigninIdentifyRequestSchema, type SigninStepResponse } from "@onboard/api-types";
import { useQueryClient } from "@tanstack/react-query";
import { useRequireStep } from "../hooks/signin/useRequireStep";
import { authProvider } from "../lib/auth";
import { SIGNIN_STATE_KEY } from "../hooks/signin/useSignin";
import { useStepAction } from "../hooks/signin/useStepAction";
import { SIGNIN_LINKS } from "../lib/signinLinks";
import { createPasskey, PasskeyError, passkeysSupported } from "../lib/webauthn";
import { postLockedResendInvitation, postRequestInvitation } from "../services/signinApi";
import {
  postActivationContinue,
  postActivationMfa,
  postActivationMfaResend,
  postActivationPasskey,
  postActivationPasskeyOptions,
  postActivationPassword,
  postActivationSkipPasskey,
  postActivationStart,
} from "../services/signinTransport";
import { Route as rootRoute } from "./__root";
import {
  Alert,
  Button,
  ButtonAnchor,
  Divider,
  Heading,
  Intro,
  ProgressRing,
  StatusMessage,
  StepLabel,
  TextAnchor,
  TextButton,
  TextField,
} from "@onboard/ui";
import { SignInHelp } from "../components/signin/SignInHelp";
import { LegalLine, SignInLayout } from "../components/signin/SignInLayout";

// ---------------------------------------------------------------------------
// Entry: /activate?token=... (the invitation email's "Begin onboarding" link).
// The link opens the Log In screen for the invited email (below).
// ---------------------------------------------------------------------------

export const ActivateRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate",
  validateSearch: (search: Record<string, unknown>): { token?: string } => ({
    token:
      typeof search.token === "string" && search.token.length <= 512 ? search.token : undefined,
  }),
  component: ActivateEntry,
});

function ActivateEntry() {
  const { token } = ActivateRoute.useSearch();
  const { run, goToStep } = useStepAction();
  const navigate = useNavigate();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // StrictMode / re-render: open the link once
    started.current = true;
    // Take the token out of the address bar (through the router, so its own
    // history state stays intact). The page also sends no Referer (index.html).
    void navigate({ to: "/activate", search: {}, replace: true });
    if (!token) {
      void navigate({ to: "/activate/expired", replace: true });
      return;
    }
    void (async () => {
      const outcome = await run(() => postActivationStart(token));
      if (outcome?.kind === "result") {
        // Replace the entry in history, so Back never reopens the link page.
        await goToStep(outcome.result, { replace: true });
      } else if (outcome?.kind === "rate_limited") {
        await navigate({ to: "/login/error", search: { ref: undefined }, replace: true });
      } else {
        // Any other failure (malformed or unreadable link): treat as expired.
        await navigate({ to: "/activate/expired", replace: true });
      }
    })();
  }, [token, run, goToStep, navigate]);

  return (
    <SignInLayout>
      <p role="status" className="text-slate flex items-center gap-3 text-sm">
        <ProgressRing size={24} />
        {EMAIL_SCREEN.submitting}
      </p>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// The invitation's Log In screen: 0.1 with the invited email filled in. Continue
// goes on to the three setup steps: create a password (2.8), set up a passkey
// (2.7), then the one emailed code (2.9). The email can't be changed here: the
// invitation is for that address.
// ---------------------------------------------------------------------------

export const ActivationLoginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/login",
  component: ActivationLoginScreen,
});

function ActivationLoginScreen() {
  const { ready, email } = useRequireStep("activation_signin");
  const { run, pending, goToStep } = useStepAction();
  const [error, setError] = useState<string | null>(null);

  async function onContinue() {
    setError(null);
    const outcome = await run(postActivationContinue);
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  if (!ready) return <SignInLayout glow={false}>{null}</SignInLayout>;

  return (
    <SignInLayout glow={false}>
      <div className="flex flex-col gap-6">
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void onContinue();
          }}
          className="flex flex-col gap-6"
        >
          <Heading>{EMAIL_SCREEN.title}</Heading>
          <div className="flex flex-col gap-8">
            <div className="flex flex-col gap-4">
              <TextField
                id="email"
                label={EMAIL_SCREEN.emailLabel}
                type="email"
                autoComplete="username"
                value={email}
                readOnly
                aria-describedby={error ? "activation-login-error" : undefined}
              />
              {error && <Alert id="activation-login-error">{error}</Alert>}
            </div>
            <Button fullWidth type="submit" aria-disabled={pending}>
              {pending ? EMAIL_SCREEN.submitting : EMAIL_SCREEN.submit}
            </Button>
          </div>
        </form>
        <Divider />
        <SignInHelp />
        <LegalLine />
      </div>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// Step 1 of 3: 2.8 Create your password
// ---------------------------------------------------------------------------

export const PasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/password",
  component: CreatePasswordScreen,
});

function CreatePasswordScreen() {
  const { ready, customerName } = useRequireStep("create_password");
  if (!ready) return <SignInLayout>{null}</SignInLayout>;
  return (
    // Figma 1:1066 (no glow on this screen).
    <SignInLayout glow={false}>
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <StepLabel>{ACTIVATION_STEPS.label(1)}</StepLabel>
          <Heading>{CREATE_PASSWORD_SCREEN.title}</Heading>
          <Intro>{CREATE_PASSWORD_SCREEN.body(customerName)}</Intro>
        </div>
        {/* Accepted: on to the passkey (with its creation options). */}
        <NewPasswordForm
          labels={CREATE_PASSWORD_SCREEN}
          submit={postActivationPassword}
          showLabel={PASSWORD_SCREEN.show}
          hideLabel={PASSWORD_SCREEN.hide}
        />
      </div>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// Step 2 of 3: 2.7 Set up a passkey, and 2.10 when this device can't create one
// ---------------------------------------------------------------------------

export const PasskeyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/passkey",
  component: CreatePasskeyScreen,
});

// waiting: the browser prompt is open. cancelled: the user (or the browser, when the device
// has no passkey option: browsers report both the same way) dismissed it. failed: the device or
// the identity provider refused the new passkey. unsupported: no passkey support here at all.
type PasskeyPhase = "idle" | "waiting" | "cancelled" | "failed" | "unsupported";

function CreatePasskeyScreen() {
  const { ready, error: stepError } = useRequireStep("create_passkey");
  const { run, pending, goToStep } = useStepAction();
  const queryClient = useQueryClient();
  const [phase, setPhase] = useState<PasskeyPhase>("idle");
  const [rateLimited, setRateLimited] = useState(false);
  // The pending browser prompt; aborted when the user leaves, skips or starts
  // again, so an abandoned prompt can never finish later and move them anywhere.
  const prompt = useRef<AbortController | null>(null);

  async function create() {
    // Try again stays focusable while busy (aria-disabled), so a repeat click
    // lands here: it must not abort the request already under way.
    if (pending) return;
    prompt.current?.abort();
    const controller = new AbortController();
    prompt.current = controller;
    setRateLimited(false);
    // Read the creation options once, then drop them from the cache: the
    // challenge is single use and the options include the user's email.
    const state = queryClient.getQueryData<SigninStepResponse>(SIGNIN_STATE_KEY);
    let options = state?.passkeyOptions ?? null;
    if (state) queryClient.setQueryData(SIGNIN_STATE_KEY, { ...state, passkeyOptions: null });
    if (!options) {
      // Refresh or Try again: ask for fresh creation options.
      const fresh = await run(postActivationPasskeyOptions);
      if (controller.signal.aborted) return;
      if (fresh?.kind === "rate_limited") {
        // Show Try again and the skip, so they can retry once the limit passes.
        setPhase("failed");
        return setRateLimited(true);
      }
      if (!fresh) return;
      // The request failed and recovery kept this step (otherwise it moved on):
      // show Try again and the skip rather than an empty screen.
      if (fresh.kind === "recovered") return setPhase("failed");
      if (fresh.result.step !== "create_passkey") return void goToStep(fresh.result);
      options = fresh.result.passkeyOptions ?? null;
    }
    // No options to create a passkey with: offer a retry or going on without one.
    if (!options) return setPhase("failed");
    setPhase("waiting");
    let credential: Record<string, unknown>;
    try {
      credential = await createPasskey(options, controller.signal);
    } catch (err) {
      if (controller.signal.aborted) return; // left the screen, skipped or started again
      const kind = err instanceof PasskeyError ? err.kind : "failed";
      setPhase(kind);
      return;
    }
    if (controller.signal.aborted) return;
    const outcome = await run(() => postActivationPasskey(credential));
    if (controller.signal.aborted) return;
    if (outcome?.kind === "rate_limited") {
      setPhase("failed");
      return setRateLimited(true);
    }
    if (outcome?.kind !== "result") return setPhase("failed");
    if (outcome.result.step === "create_passkey") return setPhase("failed");
    await goToStep(outcome.result);
  }

  // Start the browser prompt once per visit to this screen, unless this
  // browser has no passkeys or the last attempt already failed (a refresh
  // after 2.10). The cleanup aborts it (also under StrictMode's test unmount,
  // after which the effect runs again and starts a fresh prompt).
  useEffect(() => {
    if (!ready) return;
    if (!passkeysSupported()) {
      setPhase("unsupported");
      return;
    }
    if (stepError === "passkey_failed") {
      setPhase("failed");
      return;
    }
    void create();
    return () => prompt.current?.abort();
  }, [ready]); // create() reads fresh state each time, so it is not a dependency

  function cancelPrompt() {
    prompt.current?.abort();
    setPhase("cancelled");
  }

  async function skip() {
    prompt.current?.abort();
    setRateLimited(false);
    const outcome = await run(postActivationSkipPasskey);
    if (outcome?.kind === "rate_limited") return setRateLimited(true);
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  const message = rateLimited
    ? RATE_LIMITED
    : phase === "cancelled"
      ? CREATE_PASSKEY_SCREEN.cancelled
      : phase === "failed"
        ? CREATE_PASSKEY_SCREEN.failed
        : phase === "unsupported"
          ? CREATE_PASSKEY_SCREEN.unsupported
          : null;
  const canRetry = phase === "cancelled" || phase === "failed";

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <div className="flex flex-col gap-2">
          <StepLabel>{ACTIVATION_STEPS.label(2)}</StepLabel>
          <Heading>{CREATE_PASSKEY_SCREEN.title}</Heading>
          <Intro>{CREATE_PASSKEY_SCREEN.body}</Intro>
        </div>
        {phase === "waiting" && (
          <div className="flex flex-col gap-2">
            <p role="status" className="text-text-legal flex items-center gap-3 text-sm">
              <ProgressRing size={28} />
              {CREATE_PASSKEY_SCREEN.waiting}
            </p>
            {/* A prompt that never comes back (or a device with nothing to offer) must not
                leave the customer stuck: cancel it, then retry or continue without. */}
            <p className="text-sm leading-6">
              <TextButton onClick={cancelPrompt}>{CREATE_PASSKEY_SCREEN.cancel}</TextButton>
            </p>
          </div>
        )}
        {message && <Alert>{message}</Alert>}
        {canRetry && (
          <Button fullWidth onClick={() => void create()} aria-disabled={pending}>
            {CREATE_PASSKEY_SCREEN.tryAgain}
          </Button>
        )}
        {phase === "unsupported" && (
          <Button fullWidth onClick={() => void skip()} aria-disabled={pending}>
            {CREATE_PASSKEY_SCREEN.skip}
          </Button>
        )}
        {canRetry && (
          <div className="flex flex-col gap-1">
            {phase === "cancelled" && (
              <p className="text-slate text-sm leading-6">
                {CREATE_PASSKEY_SCREEN.cancelledSkipHint}
              </p>
            )}
            <p className="text-sm leading-6">
              <TextButton onClick={() => void skip()} disabled={pending}>
                {CREATE_PASSKEY_SCREEN.skip}
              </TextButton>
            </p>
          </div>
        )}
      </div>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// Step 3 of 3: 2.9 the one emailed code, then 2.11 ready
// ---------------------------------------------------------------------------

export const SecondStepRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/second-step",
  component: EmailCodeScreen,
});

// 2.9: the one emailed code, after the password and passkey. It proves the
// invited inbox and sets up the code emailed at every login.
function EmailCodeScreen() {
  return (
    <CodeStep
      step="enroll_mfa"
      stepLabel={ACTIVATION_STEPS.label(3)}
      title={ENROLL_MFA_SCREEN.title}
      intro={ENROLL_MFA_SCREEN.sentTo}
      submitLabel={ENROLL_MFA_SCREEN.submit}
      submit={postActivationMfa}
      resend={postActivationMfaResend}
    />
  );
}

export const ReadyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/ready",
  beforeLoad() {
    // Only meaningful right after activation (which signs the user in).
    if (!authProvider.isAuthenticated()) throw redirect({ to: "/login" });
  },
  component: AccountReadyScreen,
});

function AccountReadyScreen() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <Heading>{ACCOUNT_READY_SCREEN.title}</Heading>
        <Intro>{ACCOUNT_READY_SCREEN.body}</Intro>
        <Button
          fullWidth
          onClick={() => {
            queryClient.clear();
            void navigate({ to: "/" });
          }}
        >
          {ACCOUNT_READY_SCREEN.continue}
        </Button>
      </div>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// 2.5 Expired invitation, 2.2b Existing account, 2.4 Verification locked
// ---------------------------------------------------------------------------

export const ExpiredRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/expired",
  component: ExpiredInvitationScreen,
});

function ExpiredInvitationScreen() {
  const { run, pending, goToStep } = useStepAction();
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<{ devLink?: string | null } | null>(null);

  async function onSubmit() {
    setError(null);
    if (!SigninIdentifyRequestSchema.shape.email.safeParse(email.trim()).success) {
      return setError(EMAIL_SCREEN.invalidEmail);
    }
    const outcome = await run(() => postRequestInvitation(email.trim()));
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    // Only an "invitation sent" answer is a send. A failed answer (the reference
    // screen) must not read as sent.
    if (outcome.result.step === "invitation_sent") setSent({ devLink: outcome.result.devLink });
    else await goToStep(outcome.result);
  }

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
        <Heading>{EXPIRED_INVITATION_SCREEN.title}</Heading>
        <Intro>{EXPIRED_INVITATION_SCREEN.body}</Intro>
        {sent ? (
          <>
            <StatusMessage>{INVITATION_SENT}</StatusMessage>
            <DevLinkNote href={sent.devLink} />
          </>
        ) : (
          <>
            <TextField
              id="invite-email"
              label={EXPIRED_INVITATION_SCREEN.emailLabel}
              type="email"
              autoComplete="email"
              placeholder={EMAIL_SCREEN.emailPlaceholder}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              errorText={error === EMAIL_SCREEN.invalidEmail ? error : undefined}
            />
            {error && error !== EMAIL_SCREEN.invalidEmail && <Alert>{error}</Alert>}
            <Button fullWidth type="submit" aria-disabled={pending}>
              {EXPIRED_INVITATION_SCREEN.submit}
            </Button>
          </>
        )}
      </form>
    </SignInLayout>
  );
}

export const ExistingRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/existing",
  component: ExistingAccountScreen,
});

function ExistingAccountScreen() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const masked = queryClient.getQueryData<SigninStepResponse>(SIGNIN_STATE_KEY)?.maskedEmail ?? "";
  useEffect(() => {
    // Refresh or deep link: nothing to show, go and sign in.
    if (!masked) void navigate({ to: "/login", replace: true });
  }, [masked, navigate]);
  return (
    <SignInLayout showLegalLine>
      <div className="flex flex-col gap-5">
        <Heading>{EXISTING_ACCOUNT_SCREEN.title}</Heading>
        <Intro>{EXISTING_ACCOUNT_SCREEN.body(masked)}</Intro>
        <Button fullWidth onClick={() => void navigate({ to: "/login" })}>
          {EXISTING_ACCOUNT_SCREEN.signIn}
        </Button>
        <p className="text-sm leading-6">
          <Link
            to="/login"
            className="text-primary hover:text-primary-hover focus-visible:ring-primary rounded-sm font-medium focus-visible:outline-none focus-visible:ring-2"
          >
            {EXISTING_ACCOUNT_SCREEN.notMine}
          </Link>
        </p>
        <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
          <span>{EXISTING_ACCOUNT_SCREEN.helpPrefix}</span>
          <TextAnchor variant="secondary" chevron="right" href={SIGNIN_LINKS.contactRepresentative}>
            {EXISTING_ACCOUNT_SCREEN.contactSpecialist}
          </TextAnchor>
        </p>
      </div>
    </SignInLayout>
  );
}

export const LockedRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/locked",
  component: VerificationLockedScreen,
});

function VerificationLockedScreen() {
  const { ready } = useRequireStep("verification_locked");
  const { run, pending, goToStep } = useStepAction();
  const [sent, setSent] = useState<{ devLink?: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function requestNew() {
    setError(null);
    const outcome = await run(postLockedResendInvitation);
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind !== "result") return;
    if (outcome.result.step === "invitation_sent")
      return setSent({ devLink: outcome.result.devLink });
    await goToStep(outcome.result);
  }

  if (!ready && !sent) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <Heading>{VERIFICATION_LOCKED_SCREEN.title}</Heading>
        <Intro>{VERIFICATION_LOCKED_SCREEN.body}</Intro>
        {sent ? (
          <>
            <StatusMessage>{INVITATION_SENT}</StatusMessage>
            <DevLinkNote href={sent.devLink} />
          </>
        ) : (
          <Button fullWidth onClick={() => void requestNew()} aria-disabled={pending}>
            {VERIFICATION_LOCKED_SCREEN.requestNew}
          </Button>
        )}
        {error && <Alert>{error}</Alert>}
        <ButtonAnchor
          variant="secondary"
          fullWidth
          unavailableHint={LINK_UNAVAILABLE}
          href={SIGNIN_LINKS.support}
        >
          {VERIFICATION_LOCKED_SCREEN.contactSupport}
        </ButtonAnchor>
      </div>
    </SignInLayout>
  );
}

export const activationRoutes = [
  ActivateRoute,
  ActivationLoginRoute,
  PasswordRoute,
  PasskeyRoute,
  SecondStepRoute,
  ReadyRoute,
  ExpiredRoute,
  ExistingRoute,
  LockedRoute,
];
