import { createRoute, useNavigate } from "@tanstack/react-router";
import { SIGNED_OUT_SCREEN } from "../../content/signinCopy";
import { Route as rootRoute } from "../__root";
import { Button, Heading, Intro } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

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
      {/* Figma 1:1874 */}
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <Heading>{SIGNED_OUT_SCREEN.title}</Heading>
          <Intro>{SIGNED_OUT_SCREEN.body}</Intro>
        </div>
        <Button fullWidth onClick={() => void navigate({ to: "/login" })}>
          {SIGNED_OUT_SCREEN.signInAgain}
        </Button>
      </div>
    </SignInLayout>
  );
}
