import { getEnv, type SigninStepResponse } from "@mckesson/api-types";
import { useQueryClient } from "@tanstack/react-query";
import { createRoute, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import { STAFF_REDIRECT_SCREEN } from "../../content/signinCopy";
import { SIGNIN_STATE_KEY } from "../../hooks/signin/useSignin";
import { Route as rootRoute } from "../__root";
import { Heading, Intro, ProgressRing } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

// Short pause so the screen is readable before the browser leaves.
const HANDOFF_DELAY_MS = 800;

// The staff app's origin (VITE_STAFF_APP_URL). Only URLs on it are followed.
function staffAppOrigin(): string | null {
  try {
    return new URL(getEnv("VITE_STAFF_APP_URL", "http://localhost:5174")).origin;
  } catch {
    return null;
  }
}

// Only a URL on the configured staff app origin is followed, and only https
// unless that origin is a localhost development server.
export function staffSigninTarget(
  result: SigninStepResponse | undefined,
  allowedOrigin: string | null = staffAppOrigin(),
): string | null {
  if (result?.step !== "staff" || !result.redirectTo || !allowedOrigin) return null;
  try {
    const url = new URL(result.redirectTo);
    const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
    if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) return null;
    return url.origin === allowedOrigin ? url.toString() : null;
  } catch {
    return null;
  }
}

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/redirecting",
  component: StaffRedirectScreen,
});

// 1.1 Redirecting to McKesson Sign-In: staff go to the staff app, which signs
// them in through McKesson's identity provider.
function StaffRedirectScreen() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const target = staffSigninTarget(queryClient.getQueryData<SigninStepResponse>(SIGNIN_STATE_KEY));

  useEffect(() => {
    if (!target) {
      void navigate({ to: "/login" }); // refresh or deep link: start again
      return;
    }
    const id = window.setTimeout(() => {
      // Forget the hand-off and replace this history entry, so Back from the
      // staff sign-in returns to the email screen instead of bouncing again.
      queryClient.removeQueries({ queryKey: SIGNIN_STATE_KEY });
      window.location.replace(target);
    }, HANDOFF_DELAY_MS);
    return () => window.clearTimeout(id);
  }, [target, navigate, queryClient]);

  return (
    <SignInLayout>
      {/* Figma 1:1650 */}
      <div className="flex flex-col gap-8">
        <div className="flex flex-col gap-2">
          <Heading>{STAFF_REDIRECT_SCREEN.title}</Heading>
          <Intro>{STAFF_REDIRECT_SCREEN.body}</Intro>
        </div>
        <p role="status" className="text-mck-navy-80 type-body-m flex items-center gap-5">
          <ProgressRing size={48} />
          {STAFF_REDIRECT_SCREEN.waiting}
        </p>
      </div>
    </SignInLayout>
  );
}
