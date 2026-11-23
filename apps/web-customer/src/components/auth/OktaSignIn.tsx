import { useState } from "react";
import { ApiError, routeSignIn } from "../../services/onboardingApi";
import { EmailForm } from "./EmailForm";

export function signInErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 422) return "Enter a valid email address.";
    if (err.status === 429) return "Too many attempts. Please wait a minute and try again.";
    if (err.status === 503) return "Sign-in is temporarily unavailable. Please try again later.";
  }
  return "We couldn't start sign-in. Please try again.";
}

// Okta asks for a username on its own page. Passing the email already typed here as
// login_hint pre-fills it. It is only a hint; Okta still authenticates the user.
export function withLoginHint(loginUrl: string, email: string): string {
  const separator = loginUrl.includes("?") ? "&" : "?";
  return `${loginUrl}${separator}login_hint=${encodeURIComponent(email)}`;
}

// The one sign-in page for staff and customers. The backend decides which Okta
// login to start from the email's domain; credentials are never typed here, the
// browser is sent to Okta's hosted login.
export function OktaSignIn() {
  const [error, setError] = useState("");
  // Stays true after a successful route so the button doesn't re-enable while
  // the browser navigates away.
  const [redirecting, setRedirecting] = useState(false);

  const handleSubmit = async (email: string) => {
    setError("");
    try {
      const route = await routeSignIn(email);
      setRedirecting(true);
      window.location.assign(withLoginHint(route.login_url, email));
    } catch (err) {
      setError(signInErrorMessage(err));
    }
  };

  return (
    <div className="mx-auto mt-20 max-w-sm p-6">
      <h1 className="text-text-primary mb-2 text-2xl font-semibold">Sign in</h1>
      <p className="text-text-secondary mb-6 text-sm">Enter your work email to continue.</p>
      <EmailForm
        onSubmit={handleSubmit}
        error={error}
        submitLabel="Continue"
        pendingLabel={redirecting ? "Redirecting..." : "Checking..."}
      />
    </div>
  );
}
