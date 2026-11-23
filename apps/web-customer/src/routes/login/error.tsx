import { createRoute, useNavigate } from "@tanstack/react-router";
import { SignInLayout } from "../../components/signin/SignInLayout";
import {
  SignInButton,
  SignInButtonLink,
  SignInHeading,
  SignInIntro,
} from "../../components/signin/controls";
import { FAILURE_SCREEN, STAFF_FAILURE_SCREEN } from "../../content/signinCopy";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { Route as rootRoute } from "../__root";

// Only a well-formed reference is shown, so the URL cannot inject text.
const REFERENCE = /^[A-Z]{2,10}-[A-Z]{2,10}-\d{5}$/;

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
        <SignInHeading>{copy.title}</SignInHeading>
        <SignInIntro>{copy.body}</SignInIntro>
        <SignInButton onClick={() => void navigate({ to: "/login" })}>{copy.retry}</SignInButton>
        <SignInButtonLink href={support}>{copy.contact}</SignInButtonLink>
        {ref && (
          <p className="text-text-legal text-sm leading-6">{FAILURE_SCREEN.reference(ref)}</p>
        )}
      </div>
    </SignInLayout>
  );
}
