import { createRoute, useNavigate } from "@tanstack/react-router";
import { SignInLayout } from "../../components/signin/SignInLayout";
import {
  SignInButton,
  SignInButtonLink,
  SignInHeading,
  SignInIntro,
} from "../../components/signin/controls";
import { LOCKED_SCREEN } from "../../content/signinCopy";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { Route as rootRoute } from "../__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/locked",
  component: LockedScreen,
});

// 3.5 Account Locked. Purely informational: the lock lives at the identity
// provider, so there is no step state to check here.
function LockedScreen() {
  const support = SIGNIN_LINKS.support;
  const navigate = useNavigate();
  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <SignInHeading>{LOCKED_SCREEN.title}</SignInHeading>
        <SignInIntro>{LOCKED_SCREEN.body}</SignInIntro>
        <SignInButton onClick={() => void navigate({ to: "/forgot-password" })}>
          {LOCKED_SCREEN.resetPassword}
        </SignInButton>
        <SignInButtonLink href={support}>{LOCKED_SCREEN.contactSupport}</SignInButtonLink>
      </div>
    </SignInLayout>
  );
}
