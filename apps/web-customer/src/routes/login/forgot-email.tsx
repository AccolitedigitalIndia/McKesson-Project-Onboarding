import { createRoute, useNavigate } from "@tanstack/react-router";
import { SignInLayout } from "../../components/signin/SignInLayout";
import { SignInButton, SignInHeading, SignInIntro } from "../../components/signin/controls";
import { FORGOT_EMAIL_SCREEN } from "../../content/signinCopy";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/forgot-email",
  component: ForgotEmailScreen,
});

// "Forgot which email you used?": information only, pointing to the McKesson
// representative, with one action back to sign-in (decision: no account
// lookup; replaces wireframes 0.3 / 0.4).
function ForgotEmailScreen() {
  const navigate = useNavigate();
  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <SignInHeading>{FORGOT_EMAIL_SCREEN.title}</SignInHeading>
        <SignInIntro>{FORGOT_EMAIL_SCREEN.body}</SignInIntro>
        <SignInButton onClick={() => void navigate({ to: "/login" })}>
          {FORGOT_EMAIL_SCREEN.back}
        </SignInButton>
      </div>
    </SignInLayout>
  );
}
