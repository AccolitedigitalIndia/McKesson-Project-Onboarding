import { createRoute, useNavigate } from "@tanstack/react-router";
import { FAILURE_SCREEN, STAFF_FAILURE_SCREEN, LINK_UNAVAILABLE } from "../../content/signinCopy";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { Route as rootRoute } from "../__root";
import { Button, ButtonAnchor, Heading, Intro } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

// Only a well-formed reference is shown, so the URL cannot inject text. It may carry one opaque
// reason code between the prefix and the number (MCK-AUTH-R01-48213).
const REFERENCE = /^[A-Z]{2,10}-[A-Z]{2,10}(?:-[A-Z]\d{2})?-\d{5}$/;

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/error",
  // `who=staff` shows the staff wording (1.10); anything else the customer one (3.14).
  validateSearch: (search: Record<string, unknown>): { ref?: string; who?: "staff" } => {
    const ref =
      typeof search.ref === "string" && REFERENCE.test(search.ref) ? search.ref : undefined;
    return { ref, who: search.who === "staff" ? "staff" : undefined };
  },
  component: FailureScreen,
});

// 3.14 Sign-In Failure (customers) and 1.10 Sign-In Failure (staff).
function FailureScreen() {
  const { ref, who } = Route.useSearch();
  const navigate = useNavigate();
  const staff = who === "staff";
  const copy = staff
    ? { ...STAFF_FAILURE_SCREEN, contact: STAFF_FAILURE_SCREEN.contactItSupport }
    : { ...FAILURE_SCREEN, contact: FAILURE_SCREEN.contactSupport };
  const support = staff ? SIGNIN_LINKS.itSupport : SIGNIN_LINKS.support;
  return (
    <SignInLayout>
      <div className="flex flex-col gap-5">
        <Heading>{copy.title}</Heading>
        <Intro>{copy.body}</Intro>
        <Button fullWidth onClick={() => void navigate({ to: "/login" })}>
          {copy.retry}
        </Button>
        <ButtonAnchor
          variant="secondary"
          fullWidth
          unavailableHint={LINK_UNAVAILABLE}
          href={support}
        >
          {copy.contact}
        </ButtonAnchor>
        {ref && (
          <p className="text-text-legal text-sm leading-6">{FAILURE_SCREEN.reference(ref)}</p>
        )}
      </div>
    </SignInLayout>
  );
}
