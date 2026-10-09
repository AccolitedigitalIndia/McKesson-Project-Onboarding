import { createRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { authProvider } from "../lib/auth";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/auth/callback",
  component: AuthCallbackPage,
});

// Okta redirects here with ?code=...&state=.... handleCallback() exchanges the
// code for tokens (proving the PKCE verifier) and then navigates to "/".
function AuthCallbackPage() {
  const [error, setError] = useState("");

  useEffect(() => {
    authProvider.handleCallback?.().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    });
  }, []);

  if (error) {
    return (
      <div className="mx-auto mt-20 max-w-sm p-6 text-center">
        <h1 className="text-text-primary mb-2 text-xl font-semibold">Sign-in failed</h1>
        <p className="rounded-input bg-error-bg text-error-text mb-4 px-3 py-2 text-sm">{error}</p>
        <a href="/login" className="text-primary text-sm underline">
          Back to sign in
        </a>
      </div>
    );
  }
  return (
    <div className="mx-auto mt-20 max-w-sm p-6 text-center">
      <p className="text-text-secondary text-sm">Signing you in...</p>
    </div>
  );
}
