import { createRoute, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { useForm } from "@tanstack/react-form";
import { authProvider } from "../lib/auth";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: LoginPage,
});

type OtpStep = { email: string; verify: (token: string) => Promise<void> };

function LoginPage() {
  // error is API-level state, not field validation — useState is correct here
  const [error, setError] = useState("");
  const [otpStep, setOtpStep] = useState<OtpStep | null>(null);
  const navigate = useNavigate();

  const emailForm = useForm({
    defaultValues: { email: "" },
    onSubmit: async ({ value }) => {
      setError("");
      try {
        const result = await authProvider.signIn(value.email);
        if (result.kind === "complete") {
          await navigate({ to: "/" });
        } else {
          setOtpStep({ email: value.email, verify: result.verify });
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Login failed");
      }
    },
  });

  const codeForm = useForm({
    defaultValues: { code: "" },
    onSubmit: async ({ value }) => {
      if (!otpStep) return;
      setError("");
      try {
        await otpStep.verify(value.code);
        await navigate({ to: "/" });
      } catch (err) {
        setError(err instanceof Error ? err.message : "Invalid code");
      }
    },
  });

  if (otpStep) {
    return (
      <LoginShell>
        <div className="mx-auto mt-20 max-w-sm p-6">
          <h1 className="text-text-primary mb-6 text-2xl font-semibold">Enter your sign-in code</h1>
          <p className="text-text-secondary mb-2 text-sm">
            We sent a code to <strong>{otpStep.email}</strong>.
          </p>
          <p className="text-text-secondary mb-4 text-sm">
            If you don't see it within a minute or two, check your spam folder.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              e.stopPropagation();
              void codeForm.handleSubmit();
            }}
            className="flex flex-col gap-4"
          >
            <div>
              <label htmlFor="code" className="text-text-secondary mb-1 block text-sm font-medium">
                Code
              </label>
              <codeForm.Field name="code">
                {(field) => (
                  <input
                    id="code"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    pattern="\d{4,10}"
                    maxLength={10}
                    value={field.state.value}
                    onChange={(e) => field.handleChange(e.target.value)}
                    onBlur={field.handleBlur}
                    placeholder="12345678"
                    required
                    className="rounded-input border-border bg-surface text-text-primary placeholder:text-text-secondary focus:ring-primary block w-full border px-3 py-2 text-base tracking-widest focus:outline-none focus:ring-2"
                  />
                )}
              </codeForm.Field>
            </div>
            {error && (
              <p className="rounded-input bg-error-bg text-error-text px-3 py-2 text-sm">{error}</p>
            )}
            <codeForm.Subscribe selector={(state) => state.isSubmitting}>
              {(isSubmitting) => (
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="rounded-button bg-cta text-cta-text hover:bg-cta-hover cursor-pointer px-6 py-3 font-bold transition-colors duration-150 disabled:opacity-50"
                >
                  {isSubmitting ? "Verifying..." : "Verify"}
                </button>
              )}
            </codeForm.Subscribe>
          </form>
        </div>
      </LoginShell>
    );
  }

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
