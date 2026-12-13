import { createRoute, useNavigate } from "@tanstack/react-router";
import { FORGOT_EMAIL_SCREEN } from "../../content/signinCopy";
import { Route as rootRoute } from "../__root";
import { Button, Heading, Intro } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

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
      {/* Figma 1:1746 */}
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <Heading>{FORGOT_EMAIL_SCREEN.title}</Heading>
          <Intro>{FORGOT_EMAIL_SCREEN.body}</Intro>
        </div>
        <Button fullWidth onClick={() => void navigate({ to: "/login" })}>
          {FORGOT_EMAIL_SCREEN.back}
        </Button>
      </div>
    </SignInLayout>
  );
}
