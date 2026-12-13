import type { SigninStep } from "@mckesson/api-types";
import { useEffect } from "react";
import { useGoToStep, useSigninState } from "./useSignin";

// Keeps a step's screen honest: if the server says the attempt is on a
// different step (refresh, back button, deep link, expired attempt), go there.
// The server enforces the order anyway; this only keeps the UI in sync.
export function useRequireStep(expected: SigninStep) {
  const state = useSigninState();
  const { goToStep } = useGoToStep();
  const data = state.data;
  // Only a failure with nothing cached sends the user back: a transient error
  // on a refetch keeps the screen they are on.
  const lost = state.isError && !data;

  useEffect(() => {
    if (lost) {
      void goToStep({ step: "email" });
    } else if (data && data.step !== expected) {
      // not_found never belongs on a step screen; restart at the email.
      void goToStep(data.step === "not_found" || data.step === "staff" ? { step: "email" } : data);
    }
  }, [data, lost, expected, goToStep]);

  return {
    ready: data?.step === expected,
    maskedEmail: data?.maskedEmail ?? "",
    // The full email: only the invitation's Log In screen (activation_signin) gets it.
    email: data?.email ?? "",
    hasPasskey: data?.hasPasskey ?? false,
    lostPasskey: data?.lostPasskey ?? false,
    customerName: data?.customerName ?? "",
    maxAttempts: data?.maxAttempts ?? 3,
    error: data?.error ?? null,
  };
}
