import { SigninIdentifyRequestSchema, WEB_ENV } from "@lasso/api-types";
import { useForm } from "@tanstack/react-form";
import { createRoute, Link, redirect, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { SignInLayout, SignInLegalLine } from "../components/signin/SignInLayout";
import { OptionalLink } from "../components/signin/OptionalLink";
import {
  SignInAlert,
  SignInButton,
  SignInField,
  SignInHeading,
  SignInIntro,
} from "../components/signin/controls";
import { EMAIL_SCREEN, NOT_FOUND_SCREEN, RATE_LIMITED } from "../content/signinCopy";
import { useGoToStep, useIdentify } from "../hooks/signin/useSignin";
import { authProvider } from "../lib/auth";
import { SIGNIN_LINKS } from "../lib/signinLinks";
import { ApiError } from "../services/onboardingApi";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  beforeLoad() {
    // Already signed in: nothing to do here.
    if (WEB_ENV.authProvider === "bff" && authProvider.isAuthenticated()) {
      throw redirect({ to: "/" });
    }
  },
  component: LoginPage,
});

function LoginPage() {
  return WEB_ENV.authProvider === "bff" ? <EmailScreen /> : <MockLogin />;
}

// 0.1 Unified Sign In, and 0.2 Account Not Recognized (same screen, error state).
function EmailScreen() {
  const identify = useIdentify();
  const { goToStep } = useGoToStep();
  const navigate = useNavigate();
  const [notFound, setNotFound] = useState(false);
  const [rateLimited, setRateLimited] = useState(false);

  const form = useForm({
    defaultValues: { email: "" },
    onSubmit: async ({ value }) => {
      setRateLimited(false);
      let result;
      try {
        result = await identify.mutateAsync(value.email.trim());
      } catch (err) {
        if (err instanceof ApiError && err.status === 429) {
          setRateLimited(true);
          return;
        }
        await navigate({ to: "/login/error", search: { ref: undefined } });
        return;
      }
      if (result.step === "not_found") {
        setNotFound(true);
        return;
      }
      setNotFound(false);
      await goToStep(result);
    },
  });

  return (
    <SignInLayout>
      {/* Spacing and order from 431:2128. */}
      <div className="flex flex-col gap-8">
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            e.stopPropagation();
            void form.handleSubmit();
          }}
          className="flex flex-col gap-6"
        >
          <div className="flex flex-col gap-2">
            <SignInHeading>{notFound ? NOT_FOUND_SCREEN.title : EMAIL_SCREEN.title}</SignInHeading>
            <SignInIntro>{notFound ? NOT_FOUND_SCREEN.intro : EMAIL_SCREEN.intro}</SignInIntro>
          </div>

          <div className="flex flex-col gap-8">
            <form.Field
              name="email"
              validators={{
                onSubmit: ({ value }) =>
                  SigninIdentifyRequestSchema.shape.email.safeParse(value.trim()).success
                    ? undefined
                    : EMAIL_SCREEN.invalidEmail,
              }}
            >
              {(field) => {
                const fieldError = field.state.meta.errors[0];
                const errorText = fieldError
                  ? String(fieldError)
                  : notFound
                    ? NOT_FOUND_SCREEN.error
                    : undefined;
                return (
                  <div className="flex flex-col gap-4">
                    <SignInField
                      id="email"
                      label={EMAIL_SCREEN.emailLabel}
                      type="email"
                      autoComplete="username"
                      autoFocus
                      required
                      value={field.state.value}
                      onChange={(e) => {
                        field.handleChange(e.target.value);
                        if (notFound) setNotFound(false);
                      }}
                      onBlur={field.handleBlur}
                      errorText={errorText}
                      aria-describedby={rateLimited ? "email-rate-limited" : undefined}
                    />
                    {rateLimited && (
                      <SignInAlert id="email-rate-limited">{RATE_LIMITED}</SignInAlert>
                    )}
                  </div>
                );
              }}
            </form.Field>

            <div className="flex flex-col gap-4">
              <form.Subscribe selector={(s) => s.isSubmitting}>
                {(isSubmitting) => (
                  <SignInButton type="submit" aria-disabled={isSubmitting}>
                    {isSubmitting
                      ? EMAIL_SCREEN.submitting
                      : notFound
                        ? NOT_FOUND_SCREEN.submit
                        : EMAIL_SCREEN.submit}
                  </SignInButton>
                )}
              </form.Subscribe>
              <p className="text-sm leading-6">
                <Link
                  to="/login/forgot-email"
                  className="text-primary hover:text-primary-hover focus-visible:ring-primary inline-flex items-center gap-1 rounded-sm font-medium focus-visible:outline-none focus-visible:ring-2"
                >
                  {EMAIL_SCREEN.forgotEmail}
                  <img
                    src="/images/icon-right-arrow.svg"
                    alt=""
                    aria-hidden="true"
                    width={16}
                    height={16}
                    className="size-4 shrink-0"
                  />
                </Link>
              </p>
            </div>
          </div>
        </form>

        <SignInLegalLine />

        <p className="flex max-w-[352px] flex-wrap items-center justify-between gap-x-4 text-sm leading-6">
          <span className="text-slate font-medium">{EMAIL_SCREEN.otherInquiries}</span>
          <OptionalLink href={SIGNIN_LINKS.itSupport} arrow>
            {EMAIL_SCREEN.itSupport}
          </OptionalLink>
        </p>
      </div>
    </SignInLayout>
  );
}

// Local dev / tests with VITE_AUTH_PROVIDER=mock: one email field that mints a
// mock JWT from the backend (no password, no code). Not used with "bff".
function MockLogin() {
  // error is API-level state, not field validation — useState is correct here
  const [error, setError] = useState("");
  const navigate = useNavigate();

  const emailForm = useForm({
    defaultValues: { email: "" },
    onSubmit: async ({ value }) => {
      setError("");
      try {
        await authProvider.signIn(value.email);
        await navigate({ to: "/" });
      } catch (err) {
        setError(err instanceof Error ? err.message : "Login failed");
      }
    },
  });

  return (
    <LoginShell>
      <div className="mx-auto mt-20 max-w-sm p-6">
        <h1 className="text-text-primary mb-6 text-2xl font-semibold">Sign in</h1>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            e.stopPropagation();
            void emailForm.handleSubmit();
          }}
          className="flex flex-col gap-4"
        >
          <div>
            <label htmlFor="email" className="text-text-secondary mb-1 block text-sm font-medium">
              Email
            </label>
            <emailForm.Field name="email">
              {(field) => (
                <input
                  id="email"
                  type="email"
                  value={field.state.value}
                  onChange={(e) => field.handleChange(e.target.value)}
                  onBlur={field.handleBlur}
                  placeholder="amit.patel@patelophthal.com"
                  required
                  className="rounded-input border-border bg-surface text-text-primary placeholder:text-text-secondary focus:ring-primary block w-full border px-3 py-2 text-base focus:outline-none focus:ring-2"
                />
              )}
            </emailForm.Field>
          </div>
          {error && (
            <p className="rounded-input bg-error-bg text-error-text px-3 py-2 text-sm">{error}</p>
          )}
          <emailForm.Subscribe selector={(state) => state.isSubmitting}>
            {(isSubmitting) => (
              <button
                type="submit"
                disabled={isSubmitting}
                className="rounded-button bg-cta text-cta-text hover:bg-cta-hover cursor-pointer px-6 py-3 font-bold transition-colors duration-150 disabled:opacity-50"
              >
                {isSubmitting ? "Signing in..." : "Sign in"}
              </button>
            )}
          </emailForm.Subscribe>
        </form>
      </div>
    </LoginShell>
  );
}

function LoginShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      {/* px-[135px]: mirrors TopNav.tsx — off-grid Figma value layout_JL8FR4 */}
      <header className="bg-surface border-border flex h-20 shrink-0 items-center border-b px-[135px]">
        <img src="/mckesson-logo.svg" alt="McKesson" height={22} className="h-[22px] w-auto" />
      </header>
      <main className="flex-1">{children}</main>
    </div>
  );
}
