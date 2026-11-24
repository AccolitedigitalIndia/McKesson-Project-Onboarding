import { createRoute, useNavigate } from "@tanstack/react-router";
import { LOCKED_SCREEN } from "../../content/signinCopy";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { Route as rootRoute } from "../__root";
import { Button, ButtonLink, Heading, Intro, UnauthLayout } from "../../design-system";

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
    <UnauthLayout>
      <div className="flex flex-col gap-5">
        <Heading>{LOCKED_SCREEN.title}</Heading>
        <Intro>{LOCKED_SCREEN.body}</Intro>
        <Button onClick={() => void navigate({ to: "/forgot-password" })}>
          {LOCKED_SCREEN.resetPassword}
        </Button>
        <ButtonLink href={support}>{LOCKED_SCREEN.contactSupport}</ButtonLink>
      </div>
    </UnauthLayout>
  );
}
