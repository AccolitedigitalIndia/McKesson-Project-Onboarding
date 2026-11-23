import { createRoute, useNavigate } from "@tanstack/react-router";
import { SignInLayout } from "../../components/signin/SignInLayout";
import { SignInButton, SignInHeading, SignInIntro } from "../../components/signin/controls";
import { SIGNED_OUT_SCREEN } from "../../content/signinCopy";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/signed-out",
  component: SignedOutScreen,
});

// 1.9b: where both apps send the user after an idle timeout.
function SignedOutScreen() {
  const navigate = useNavigate();
  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <SignInHeading>{SIGNED_OUT_SCREEN.title}</SignInHeading>
        <SignInIntro>{SIGNED_OUT_SCREEN.body}</SignInIntro>
        <SignInButton onClick={() => void navigate({ to: "/login" })}>
          {SIGNED_OUT_SCREEN.signInAgain}
        </SignInButton>
      </div>
    </SignInLayout>
  );
}
