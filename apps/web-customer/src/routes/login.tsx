import { createRoute, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { useForm } from "@tanstack/react-form";
import { WEB_ENV } from "@lasso/api-types";
import { authProvider } from "../lib/auth";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: LoginPage,
});

function LoginPage() {
  return <LoginShell>{WEB_ENV.authProvider === "okta" ? <OktaLogin /> : <MockLogin />}</LoginShell>;
}

// Okta: no form here. The button sends the browser to Okta's hosted login
// page; credentials are never typed into this app.
function OktaLogin() {
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  return (
    <div className="mx-auto mt-20 max-w-sm p-6">
      <h1 className="text-text-primary mb-6 text-2xl font-semibold">Sign in</h1>
      {error && (
        <p className="rounded-input bg-error-bg text-error-text mb-4 px-3 py-2 text-sm">{error}</p>
      )}
      <button
        type="button"
        disabled={pending}
        onClick={() => {
          setError("");
          setPending(true);
          authProvider.signIn().catch((err: unknown) => {
            setPending(false);
            setError(err instanceof Error ? err.message : "Login failed");
          });
        }}
        className="rounded-button bg-cta text-cta-text hover:bg-cta-hover w-full cursor-pointer px-6 py-3 font-bold transition-colors duration-150 disabled:opacity-50"
      >
        {pending ? "Redirecting..." : "Sign In with Okta"}
      </button>
    </div>
  );
}

// Local dev / tests: email form that mints a mock JWT from the backend.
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
