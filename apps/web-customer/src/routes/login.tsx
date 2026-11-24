import { SigninIdentifyRequestSchema, WEB_ENV } from "@lasso/api-types";
import { useForm } from "@tanstack/react-form";
import { createRoute, redirect, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { EMAIL_SCREEN, NOT_FOUND_SCREEN, RATE_LIMITED } from "../content/signinCopy";
import { useGoToStep, useIdentify } from "../hooks/signin/useSignin";
import { authProvider } from "../lib/auth";
import { SIGNIN_LINKS } from "../lib/signinLinks";
import { ApiError } from "../services/onboardingApi";
import { Route as rootRoute } from "./__root";
import { Alert, Button, Divider, Heading, Intro, TextAnchor, TextField, TextLink } from "@lasso/ui";
import { LegalLine, SignInLayout } from "../components/signin/SignInLayout";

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
    <SignInLayout footer="notice" glow={false}>
      {/* Order and spacing from Figma 1:2059 (0.1) and 1:1689 (0.2). */}
      <div className="flex flex-col gap-6">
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
            <Heading>{notFound ? NOT_FOUND_SCREEN.title : EMAIL_SCREEN.title}</Heading>
            {notFound && <Intro>{NOT_FOUND_SCREEN.intro}</Intro>}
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
                    <TextField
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
                      errorPlacement="overlay"
                      aria-describedby={rateLimited ? "email-rate-limited" : undefined}
                    />
                    {rateLimited && <Alert id="email-rate-limited">{RATE_LIMITED}</Alert>}
                  </div>
                );
              }}
            </form.Field>

            <div className="flex flex-col gap-2.5">
              <form.Subscribe selector={(s) => s.isSubmitting}>
                {(isSubmitting) => (
                  <Button fullWidth type="submit" aria-disabled={isSubmitting}>
                    {isSubmitting
                      ? EMAIL_SCREEN.submitting
                      : notFound
                        ? NOT_FOUND_SCREEN.submit
                        : EMAIL_SCREEN.submit}
                  </Button>
                )}
              </form.Subscribe>
              <p className="flex justify-center">
                <TextLink variant="secondary" chevron="right" to="/login/forgot-email">
                  {EMAIL_SCREEN.forgotEmail}
                </TextLink>
              </p>
            </div>
          </div>
        </form>

        <Divider />

        <div className="text-mck-navy-80 type-body-m flex flex-col gap-[5px]">
          <p className="font-bold">{EMAIL_SCREEN.helpTitle}</p>
          <p>{EMAIL_SCREEN.helpCustomers}</p>
          <p>
            {EMAIL_SCREEN.helpStaffPrefix}
            <TextAnchor variant="inline" href={SIGNIN_LINKS.itSupport}>
              {EMAIL_SCREEN.itSupport}
            </TextAnchor>
          </p>
        </div>

        <LegalLine />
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
