import { createRoute, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { WEB_ENV } from "@lasso/api-types";
import { authProvider } from "../lib/auth";
import { EmailForm } from "../components/auth/EmailForm";
import { OktaSignIn } from "../components/auth/OktaSignIn";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: LoginPage,
});

function LoginPage() {
  return (
    <LoginShell>{WEB_ENV.authProvider === "okta" ? <OktaSignIn /> : <MockLogin />}</LoginShell>
  );
}

// Local dev / tests: email form that mints a mock JWT from the backend.
function MockLogin() {
  // error is API-level state, not field validation — useState is correct here
  const [error, setError] = useState("");
  const navigate = useNavigate();

  const handleSubmit = async (email: string) => {
    setError("");
    try {
      await authProvider.signIn(email);
      await navigate({ to: "/" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    }
  };

  return (
    <div className="mx-auto mt-20 max-w-sm p-6">
      <h1 className="text-text-primary mb-6 text-2xl font-semibold">Sign in</h1>
      <EmailForm
        onSubmit={handleSubmit}
        error={error}
        submitLabel="Sign in"
        pendingLabel="Signing in..."
      />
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
