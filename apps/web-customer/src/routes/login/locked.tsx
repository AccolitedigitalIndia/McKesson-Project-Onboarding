import { createRoute, useNavigate } from "@tanstack/react-router";
import { LOCKED_SCREEN, LINK_UNAVAILABLE } from "../../content/signinCopy";
import { autoUnlockMinutes } from "../../lib/lockout";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { Route as rootRoute } from "../__root";
import { Button, ButtonAnchor, Heading, Intro } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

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
  const autoUnlock = autoUnlockMinutes();
  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <Heading>{LOCKED_SCREEN.title}</Heading>
        <Intro>{LOCKED_SCREEN.body}</Intro>
        {autoUnlock !== undefined && <Intro>{LOCKED_SCREEN.autoUnlock(autoUnlock)}</Intro>}
        <Button fullWidth onClick={() => void navigate({ to: "/forgot-password" })}>
          {LOCKED_SCREEN.resetPassword}
        </Button>
        <ButtonAnchor
          variant="secondary"
          fullWidth
          unavailableHint={LINK_UNAVAILABLE}
          href={support}
        >
          {LOCKED_SCREEN.contactSupport}
        </ButtonAnchor>
      </div>
    </SignInLayout>
  );
}
