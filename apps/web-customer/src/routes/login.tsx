import { SigninIdentifyRequestSchema } from "@mckesson/api-types";
import { useForm } from "@tanstack/react-form";
import { createRoute, redirect, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { EMAIL_SCREEN, NOT_FOUND_SCREEN, RATE_LIMITED } from "../content/signinCopy";
import { useGoToStep, useIdentify } from "../hooks/signin/useSignin";
import { authProvider } from "../lib/auth";
import { ApiError } from "../services/onboardingApi";
import { Route as rootRoute } from "./__root";
import { Alert, Button, Divider, Heading, Intro, TextField, TextLink } from "@mckesson/ui";
import { SignInHelp } from "../components/signin/SignInHelp";
import { LegalLine, SignInLayout } from "../components/signin/SignInLayout";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  beforeLoad() {
    // Already signed in: nothing to do here.
    if (authProvider.isAuthenticated()) {
      throw redirect({ to: "/" });
    }
  },
  component: EmailScreen,
});

// 0.1 Unified Sign In, and 0.2 Account Not Recognized (same screen, error state).
function EmailScreen() {
  const identify = useIdentify();
  const { goToStep } = useGoToStep();
  const navigate = useNavigate();
  const [notFound, setNotFound] = useState(false);
  // The backend refused the address (422), for example a reserved domain the page's own check accepts.
  const [refused, setRefused] = useState(false);
  const [rateLimited, setRateLimited] = useState(false);

  const form = useForm({
    defaultValues: { email: "" },
    onSubmit: async ({ value }) => {
      setRateLimited(false);
      setRefused(false);
      let result;
      try {
        result = await identify.mutateAsync(value.email.trim());
      } catch (err) {
        if (err instanceof ApiError && err.status === 429) {
          setRateLimited(true);
          return;
        }
        if (err instanceof ApiError && err.status === 422) {
          setRefused(true);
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
    <SignInLayout glow={false}>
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
                  : refused
                    ? EMAIL_SCREEN.invalidEmail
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
                        if (refused) setRefused(false);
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

        <SignInHelp />

        <LegalLine />
      </div>
    </SignInLayout>
  );
}
