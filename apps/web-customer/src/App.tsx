import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { authInit } from "./lib/auth";
import { queryClient } from "./lib/queryClient";
import { router } from "./router";
import { OnboardingDraftProvider } from "./store/onboardingDraft";

export function App() {
  const [authReady, setAuthReady] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  useEffect(() => {
    authInit()
      .then(() => setAuthReady(true))
      .catch((err: unknown) => {
        console.error("authInit failed", err);
        setAuthError(err instanceof Error ? err.message : "Authentication setup failed");
      });
  }, []);

  if (!authReady && !authError) return null;

  return (
    <QueryClientProvider client={queryClient}>
      {authError ? (
        <div className="mx-auto mt-20 max-w-md p-6 text-center">
          <h1 className="text-text-primary mb-2 text-xl font-semibold">Unable to load</h1>
          <p className="text-text-secondary text-sm">
            Authentication setup failed: {authError}. Try refreshing the page.
          </p>
        </div>
      ) : (
        <OnboardingDraftProvider>
          <RouterProvider router={router} />
        </OnboardingDraftProvider>
      )}
    </QueryClientProvider>
  );
}
