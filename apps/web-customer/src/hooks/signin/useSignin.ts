import type { SigninStepResponse } from "@mckesson/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { SKIP_ACCESS_DENIED } from "../../lib/accessDenied";
import { bffAuthProvider } from "../../lib/auth/bff";
import {
  fetchSigninState,
  postCancelSignin,
  postCode,
  postIdentify,
  postPassword,
  postResendCode,
} from "../../services/signinTransport";

export const SIGNIN_STATE_KEY = ["signin", "state"] as const;

// An in-app path only: "/x" but not "//host", "/\host" or anything with a scheme.
const SAFE_PATH = /^\/(?![/\\])[^:]*$/;

export function safeRedirectPath(value: string | null | undefined): string {
  return value && SAFE_PATH.test(value) ? value : "/";
}

// Which step the current attempt is on, from the server (the source of truth).
// Each screen checks it so a refresh or a deep link lands on the right screen.
export function useSigninState() {
  return useQuery({
    queryKey: SIGNIN_STATE_KEY,
    queryFn: fetchSigninState,
    // Read before anyone is signed in: a refusal is the sign-in screen's to handle, not /access-denied.
    meta: SKIP_ACCESS_DENIED,
    staleTime: 0,
    retry: 1,
    // Switching to the mail app for the code must not refetch and risk a bounce.
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
}

// Moves the browser to the screen for a server step. Steps that stay on the
// current screen (an inline error, or 0.2 on the email screen) return false.
export function useGoToStep() {
  const routerNavigate = useNavigate();
  const queryClient = useQueryClient();

  async function goToStep(
    result: SigninStepResponse,
    { replace = false }: { replace?: boolean } = {},
  ): Promise<boolean> {
    // A late /state read must not overwrite the step the user just moved to.
    await queryClient.cancelQueries({ queryKey: SIGNIN_STATE_KEY });
    queryClient.setQueryData(SIGNIN_STATE_KEY, result);
    switch (result.step) {
      case "email":
        await routerNavigate({ replace, to: "/login" });
        return true;
      case "password":
        await routerNavigate({ replace, to: "/login/password" });
        return true;
      case "code":
        await routerNavigate({ replace, to: "/login/verify" });
        return true;
      case "locked":
        await routerNavigate({ replace, to: "/login/locked" });
        return true;
      case "failed":
        await routerNavigate({
          replace,
          to: "/login/error",
          search: { ref: result.reference ?? undefined },
        });
        return true;
      case "done": {
        // The BFF has set the session cookie; let the auth provider see it.
        await bffAuthProvider.refresh();
        if (!bffAuthProvider.isAuthenticated()) {
          // Signed in at the server but the session is not readable: say so
          // instead of letting the route guard bounce silently to /login.
          await routerNavigate({ replace, to: "/login/error", search: { ref: undefined } });
          return true;
        }
        queryClient.removeQueries({ queryKey: SIGNIN_STATE_KEY });
        await routerNavigate({ replace, to: safeRedirectPath(result.redirectTo) });
        queryClient.clear(); // drop anything cached while signed out
        return true;
      }
      case "staff":
        // 1.1: the screen itself sends the browser to the staff sign-in.
        await routerNavigate({ replace, to: "/login/redirecting" });
        return true;
      case "passkey":
        // The first-factor choice: password or passkey (accounts with a passkey).
        await routerNavigate({ replace, to: "/login/method" });
        return true;
      case "not_activated":
        await routerNavigate({ replace, to: "/login/not-activated" });
        return true;
      case "replace_passkey":
        // 3.12: verified after a lost passkey; a new passkey or "Not now", then signed in.
        await routerNavigate({ replace, to: "/login/new-passkey" });
        return true;
      // Invitation and activation
      case "activation_signin":
        await routerNavigate({ replace, to: "/activate/login" });
        return true;
      case "create_passkey":
        await routerNavigate({ replace, to: "/activate/passkey" });
        return true;
      case "create_password":
        await routerNavigate({ replace, to: "/activate/password" });
        return true;
      case "enroll_mfa":
        await routerNavigate({ replace, to: "/activate/second-step" });
        return true;
      case "invitation_expired":
        await routerNavigate({ replace, to: "/activate/expired" });
        return true;
      case "existing_account":
        await routerNavigate({ replace, to: "/activate/existing" });
        return true;
      case "verification_locked":
        // Too many wrong codes disable the link: the same page as an expired one, where
        // a new invitation can be requested.
        await routerNavigate({ replace, to: "/activate/expired" });
        return true;
      case "account_ready":
        // Activation ends signed in: let the auth provider see the cookie.
        await bffAuthProvider.refresh();
        await routerNavigate({ replace, to: "/activate/ready" });
        return true;
      // Password recovery
      case "reset_sent":
        await routerNavigate({ replace, to: "/forgot-password/sent" });
        return true;
      case "set_new_password":
        await routerNavigate({ replace, to: "/reset-password/new" });
        return true;
      case "reset_expired":
        await routerNavigate({ replace, to: "/reset-password/expired" });
        return true;
      case "password_updated":
        await routerNavigate({ replace, to: "/reset-password/done" });
        return true;
      // Stay on the current screen (inline outcome).
      case "not_found":
      case "invitation_sent":
        return false;
    }
  }

  // After an unexpected API error (expired attempt, missing cookie, 5xx), ask the
  // server where the attempt really is; only show 3.14 if that fails too.
  async function recover(): Promise<void> {
    try {
      const state = await fetchSigninState();
      const restart = state.step === "not_found" || state.step === "staff";
      await goToStep(restart ? { step: "email" } : state);
    } catch {
      await routerNavigate({ to: "/login/error", search: { ref: undefined } });
    }
  }

  return { goToStep, recover };
}

export function useIdentify() {
  return useMutation({ mutationFn: postIdentify, gcTime: 0, meta: SKIP_ACCESS_DENIED });
}

// Password and code mutations: gcTime 0 plus reset() by the screens after each
// submit, so the secret does not linger in the mutation cache (or devtools).
export function useSubmitPassword() {
  return useMutation({ mutationFn: postPassword, gcTime: 0, meta: SKIP_ACCESS_DENIED });
}

export function useSubmitCode() {
  return useMutation({ mutationFn: postCode, gcTime: 0, meta: SKIP_ACCESS_DENIED });
}

export function useResendCode() {
  return useMutation({ mutationFn: postResendCode, meta: SKIP_ACCESS_DENIED });
}

export function useCancelSignin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: postCancelSignin,
    meta: SKIP_ACCESS_DENIED,
    onSettled: () => queryClient.removeQueries({ queryKey: SIGNIN_STATE_KEY }),
  });
}
