import {
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  redirect,
} from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { authProvider } from "./auth";
import { DashboardHero } from "./components/DashboardHero";
import { InternalTopNav } from "./components/InternalTopNav";
import { MOCK_DASHBOARD } from "./lib/mockDashboardData";
import { SIGN_IN_URL } from "./lib/signInUrl";

const PUBLIC_PATHS = ["/login", "/auth/callback"];

const rootRoute = createRootRoute({
  beforeLoad({ location }) {
    // /auth/callback must stay reachable while logged out — it is where the
    // user lands from Okta, before any token exists.
    if (!authProvider.isAuthenticated() && !PUBLIC_PATHS.includes(location.pathname)) {
      throw redirect({ to: "/login" });
    }
  },
  component: () => <Outlet />,
  notFoundComponent: () => <p>Page not found.</p>,
});

// Command Center landing page (ported from web-customer /internal/dashboard).
function DashboardPage() {
  const dateLabel = new Intl.DateTimeFormat("en-US", {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
  }).format(new Date());

  return (
    <div className="flex min-h-screen flex-col">
      <InternalTopNav />
      <main className="flex-1 overflow-y-auto">
        <DashboardHero data={MOCK_DASHBOARD} dateLabel={dateLabel} />
      </main>
    </div>
  );
}

// One sign-in page serves staff and customers (hosted by web-customer, routed by
// email domain), so this route only forwards there.
function LoginPage() {
  useEffect(() => {
    if (SIGN_IN_URL) window.location.replace(SIGN_IN_URL);
  }, []);

  return SIGN_IN_URL ? (
    <main style={{ maxWidth: 360, margin: "80px auto", fontFamily: "sans-serif" }}>
      <p>
        Taking you to sign-in… <a href={SIGN_IN_URL}>Continue</a>
      </p>
    </main>
  ) : (
    <main style={{ maxWidth: 360, margin: "80px auto", fontFamily: "sans-serif" }}>
      <p role="alert">Sign-in is not configured. Contact your administrator.</p>
    </main>
  );
}

function CallbackPage() {
  const [error, setError] = useState("");

  useEffect(() => {
    authProvider.handleCallback().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    });
  }, []);

  if (error) {
    return (
      <main style={{ maxWidth: 360, margin: "80px auto", fontFamily: "sans-serif" }}>
        <h1>Sign-in failed</h1>
        <p role="alert">{error}</p>
        <a href="/login">Back to sign in</a>
      </main>
    );
  }
  return <p style={{ textAlign: "center", marginTop: 80 }}>Signing you in...</p>;
}

const routeTree = rootRoute.addChildren([
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/",
    beforeLoad() {
      throw redirect({ to: "/internal/dashboard" });
    },
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/dashboard",
    component: DashboardPage,
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/login", component: LoginPage }),
  createRoute({ getParentRoute: () => rootRoute, path: "/auth/callback", component: CallbackPage }),
]);

export const router = createRouter({ routeTree });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
