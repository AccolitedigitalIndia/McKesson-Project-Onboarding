import { createRoute, Link, redirect, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { CodeStep } from "../components/signin/CodeStep";
import { DevLinkNote } from "../components/signin/DevLinkNote";
import { NewPasswordForm } from "../components/signin/NewPasswordForm";
import {
  ACCOUNT_READY_SCREEN,
  CHOOSE_METHOD_SCREEN,
  CREATE_PASSKEY_SCREEN,
  CREATE_PASSWORD_SCREEN,
  ENROLL_MFA_SCREEN,
  EXISTING_ACCOUNT_SCREEN,
  EXPIRED_INVITATION_SCREEN,
  INVITATION_SENT,
  PASSWORD_SCREEN,
  RATE_LIMITED,
  VERIFICATION_LOCKED_SCREEN,
  VERIFY_EMAIL_SCREEN,
  EMAIL_SCREEN,
  LINK_UNAVAILABLE,
} from "../content/signinCopy";
import { SigninIdentifyRequestSchema, type SigninStepResponse } from "@lasso/api-types";
import { useQueryClient } from "@tanstack/react-query";
import { useRequireStep } from "../hooks/signin/useRequireStep";
import { authProvider } from "../lib/auth";
import { SIGNIN_STATE_KEY } from "../hooks/signin/useSignin";
import { useStepAction } from "../hooks/signin/useStepAction";
import { SIGNIN_LINKS } from "../lib/signinLinks";
import { createPasskey, PasskeyError, passkeysSupported } from "../lib/webauthn";
import { postLockedResendInvitation, postRequestInvitation } from "../services/signinApi";
import {
  postActivationBack,
  postActivationMethod,
  postActivationMfa,
  postActivationMfaResend,
  postActivationPasskey,
  postActivationPassword,
  postActivationResend,
  postActivationStart,
  postActivationVerify,
} from "../services/signinTransport";
import { Route as rootRoute } from "./__root";
import {
  Alert,
  Button,
  ButtonAnchor,
  Heading,
  Intro,
  ProgressRing,
  StatusMessage,
  TextAnchor,
  TextButton,
  TextField,
} from "@lasso/ui";
import { SignInLayout } from "../components/signin/SignInLayout";

// ---------------------------------------------------------------------------
// Entry: /activate?token=... (the invitation email's "Begin onboarding" link)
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
        {VERIFY_EMAIL_SCREEN.submitting}
      </p>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// 2.2 / 2.3 Verify your email
// ---------------------------------------------------------------------------

export const VerifyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/verify",
  component: () => (
    <CodeStep
      step="verify_email"
      title={VERIFY_EMAIL_SCREEN.title}
      intro={VERIFY_EMAIL_SCREEN.sentTo}
      submitLabel={VERIFY_EMAIL_SCREEN.submit}
      submit={postActivationVerify}
      resend={postActivationResend}
    />
  ),
});

// ---------------------------------------------------------------------------
// 2.6 / 2.10 Choose how you'll sign in
// ---------------------------------------------------------------------------

export const MethodRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/method",
  component: ChooseMethodScreen,
});

function ChooseMethodScreen() {
  const { ready, customerName, error: stepError } = useRequireStep("choose_method");
  const { run, pending, goToStep } = useStepAction();
  // 2.10: no passkey support in this browser, or the last attempt failed.
  const passkeyUnavailable = !passkeysSupported() || stepError === "passkey_failed";
  const [choice, setChoice] = useState<"passkey" | "password" | null>(null);
  // A choice made before the passkey became unavailable must not stick.
  const method =
    passkeyUnavailable || choice === null ? (passkeyUnavailable ? "password" : "passkey") : choice;
  const [error, setError] = useState<string | null>(null);

  async function onContinue() {
    setError(null);
    const outcome = await run(() => postActivationMethod(method));
    if (outcome?.kind === "rate_limited") return setError(RATE_LIMITED);
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout showLegalLine>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void onContinue();
        }}
        className="flex flex-col gap-5"
      >
        <Heading>{CHOOSE_METHOD_SCREEN.title}</Heading>
        <Intro>{CHOOSE_METHOD_SCREEN.body(customerName)}</Intro>
        <fieldset className="flex flex-col gap-3">
          <legend className="text-slate mb-2 text-xs leading-4">
            {CHOOSE_METHOD_SCREEN.legend}
          </legend>
          <MethodOption
            value="passkey"
            checked={method === "passkey"}
            disabled={passkeyUnavailable}
            onSelect={() => setChoice("passkey")}
            title={CHOOSE_METHOD_SCREEN.passkey}
            pill={
              passkeyUnavailable
                ? CHOOSE_METHOD_SCREEN.notAvailable
                : CHOOSE_METHOD_SCREEN.recommended
            }
            body={
              passkeyUnavailable
                ? CHOOSE_METHOD_SCREEN.passkeyBodyShort
                : CHOOSE_METHOD_SCREEN.passkeyBody
            }
            extraDescribedBy={passkeyUnavailable ? "passkey-unavailable" : undefined}
          />
          {passkeyUnavailable && (
            <Alert id="passkey-unavailable">{CHOOSE_METHOD_SCREEN.unavailable}</Alert>
          )}
          <MethodOption
            value="password"
            checked={method === "password"}
            onSelect={() => setChoice("password")}
            title={CHOOSE_METHOD_SCREEN.password}
            body={CHOOSE_METHOD_SCREEN.passwordBody}
          />
        </fieldset>
        {error && <Alert>{error}</Alert>}
        <Button fullWidth type="submit" aria-disabled={pending}>
          {passkeyUnavailable
            ? CHOOSE_METHOD_SCREEN.continueWithPassword
            : CHOOSE_METHOD_SCREEN.continue}
        </Button>
        {passkeyUnavailable && (
          <p className="text-slate flex flex-wrap items-center gap-x-1.5 text-sm leading-6">
            <span>{CHOOSE_METHOD_SCREEN.helpPrefix}</span>
            <TextAnchor
              variant="secondary"
              chevron="right"
              href={SIGNIN_LINKS.contactRepresentative}
            >
              {CHOOSE_METHOD_SCREEN.contactSpecialist}
            </TextAnchor>
          </p>
        )}
      </form>
    </SignInLayout>
  );
}

// Radio card (branded design 429:1790 "Forms / Radio Box Selection"). The
// radio's name is the title; the pill and description are its description.
function MethodOption(props: {
  value: string;
  checked: boolean;
  disabled?: boolean;
  onSelect: () => void;
  title: string;
  pill?: string;
  body: string;
  extraDescribedBy?: string;
}) {
  const id = `method-${props.value}`;
  const descId = `${id}-desc`;
  return (
    <div
      className={[
        "focus-within:ring-primary flex items-start justify-between gap-3 rounded-xl p-4 transition-colors focus-within:ring-2 focus-within:ring-offset-2",
        props.checked ? "border-primary border-2" : "border-slate-80 border",
        props.disabled ? "opacity-60" : "bg-white",
      ].join(" ")}
    >
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-2">
          <label
            htmlFor={id}
            className={[
              "text-slate text-sm font-semibold",
              props.disabled ? "cursor-not-allowed" : "cursor-pointer",
            ].join(" ")}
          >
            {props.title}
          </label>
          {props.pill && (
            <span className="bg-signin-input text-slate rounded-md px-1.5 py-0.5 text-xs font-medium">
              {props.pill}
            </span>
          )}
        </div>
        <p id={descId} className="text-slate-80 text-sm leading-6">
          {props.pill ? `${props.pill}. ` : ""}
          {props.body}
        </p>
      </div>
      <input
        id={id}
        type="radio"
        name="method"
        value={props.value}
        checked={props.checked}
        disabled={props.disabled}
        onChange={props.onSelect}
        aria-describedby={[descId, props.extraDescribedBy].filter(Boolean).join(" ")}
        className="accent-primary mt-1 size-4 shrink-0 cursor-pointer disabled:cursor-not-allowed"
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// 2.7 Create your passkey
// ---------------------------------------------------------------------------

export const PasskeyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/passkey",
  component: CreatePasskeyScreen,
});

function CreatePasskeyScreen() {
  const { ready } = useRequireStep("create_passkey");
  const { run, goToStep } = useStepAction();
  const queryClient = useQueryClient();
  const [waiting, setWaiting] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  // The pending browser prompt; aborted when the user leaves or starts again,
  // so an abandoned prompt can never finish later and move them anywhere.
  const prompt = useRef<AbortController | null>(null);

  async function create() {
    prompt.current?.abort();
    const controller = new AbortController();
    prompt.current = controller;
    // Read the creation options once, then drop them from the cache: the
    // challenge is single use and the options include the user's email.
    const state = queryClient.getQueryData<SigninStepResponse>(SIGNIN_STATE_KEY);
    let options = state?.passkeyOptions ?? null;
    if (state) queryClient.setQueryData(SIGNIN_STATE_KEY, { ...state, passkeyOptions: null });
    if (!options) {
      // Refresh, retry or deep link: ask for fresh creation options.
      const fresh = await run(() => postActivationMethod("passkey"));
      if (controller.signal.aborted) return;
      if (fresh?.kind !== "result") return;
      if (fresh.result.step !== "create_passkey") return void goToStep(fresh.result);
      options = fresh.result.passkeyOptions ?? null;
    }
    if (!options) return;
    setCancelled(false);
    setWaiting(true);
    let credential: Record<string, unknown>;
    try {
      credential = await createPasskey(options, controller.signal);
    } catch (err) {
      if (controller.signal.aborted) return; // left the screen or started again
      setWaiting(false);
      if (err instanceof PasskeyError && err.kind === "cancelled") {
        setCancelled(true);
        return;
      }
      // 2.10: this device or browser cannot create a passkey.
      const back = await run(() => postActivationBack(true));
      if (back?.kind === "result") await goToStep(back.result);
      return;
    }
    if (controller.signal.aborted) return;
    const outcome = await run(() => postActivationPasskey(credential));
    setWaiting(false);
    if (controller.signal.aborted) return;
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  // Start the browser prompt once per visit to this screen. The cleanup
  // aborts it (also under StrictMode's test unmount, after which the effect
  // runs again and starts a fresh prompt).
  useEffect(() => {
    if (!ready) return;
    void create();
    return () => prompt.current?.abort();
  }, [ready]); // create() reads fresh state each time, so it is not a dependency

  async function differentMethod() {
    prompt.current?.abort();
    const outcome = await run(() => postActivationBack(false));
    if (outcome?.kind === "result") await goToStep(outcome.result);
  }

  if (!ready) return <SignInLayout>{null}</SignInLayout>;

  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <Heading>{CREATE_PASSKEY_SCREEN.title}</Heading>
        <Intro>{CREATE_PASSKEY_SCREEN.body}</Intro>
        {waiting && (
          <p role="status" className="text-text-legal flex items-center gap-3 text-sm">
            <ProgressRing size={28} />
            {CREATE_PASSKEY_SCREEN.waiting}
          </p>
        )}
        {cancelled && (
          <>
            <Alert>{CREATE_PASSKEY_SCREEN.cancelled}</Alert>
            <Button fullWidth onClick={() => void create()}>
              {CREATE_PASSKEY_SCREEN.tryAgain}
            </Button>
          </>
        )}
        <p className="text-sm leading-6">
          <TextButton onClick={() => void differentMethod()}>
            {CREATE_PASSKEY_SCREEN.differentMethod}
          </TextButton>
        </p>
      </div>
    </SignInLayout>
  );
}

// ---------------------------------------------------------------------------
// 2.8 Create your password, 2.9 second step, 2.11 ready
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
          <Heading>{CREATE_PASSWORD_SCREEN.title}</Heading>
          <Intro>{CREATE_PASSWORD_SCREEN.body(customerName)}</Intro>
        </div>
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

export const SecondStepRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/activate/second-step",
  component: () => (
    <CodeStep
      step="enroll_mfa"
      title={ENROLL_MFA_SCREEN.title}
      intro={ENROLL_MFA_SCREEN.sentTo}
      submitLabel={ENROLL_MFA_SCREEN.submit}
      submit={postActivationMfa}
      resend={postActivationMfaResend}
    />
  ),
});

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
  VerifyRoute,
  MethodRoute,
  PasskeyRoute,
  PasswordRoute,
  SecondStepRoute,
  ReadyRoute,
  ExpiredRoute,
  ExistingRoute,
  LockedRoute,
];
