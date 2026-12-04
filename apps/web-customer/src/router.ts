import { WEB_ENV } from "@lasso/api-types";
import { createRouter } from "@tanstack/react-router";
import { Route as rootRoute } from "./routes/__root";
import { Route as indexRoute } from "./routes/index";
import { Route as loginRoute } from "./routes/login";
import { Route as loginPasswordRoute } from "./routes/login/password";
import { Route as loginVerifyRoute } from "./routes/login/verify";
import { Route as loginLockedRoute } from "./routes/login/locked";
import { Route as loginErrorRoute } from "./routes/login/error";
import { Route as loginRedirectingRoute } from "./routes/login/redirecting";
import { Route as loginSignedOutRoute } from "./routes/login/signed-out";
import { Route as homeRoute } from "./routes/home";
import { Route as loginPasskeyRoute } from "./routes/login/passkey";
import { Route as loginNotActivatedRoute } from "./routes/login/not-activated";
import { Route as loginForgotEmailRoute } from "./routes/login/forgot-email";
import { activationRoutes } from "./routes/activate";
import { recoveryRoutes } from "./routes/recovery";
import { Route as noAccessRoute } from "./routes/no-access";
import { Route as accessDeniedRoute } from "./routes/access-denied";
import { setAccessDeniedHandler, setUnauthorizedHandler } from "./lib/accessDenied";
import { authProvider } from "./lib/auth";
import { Route as onboardingLayoutRoute } from "./routes/onboarding/__layout";
import { Route as welcomeRoute } from "./routes/onboarding/welcome";
import { Route as step1Route } from "./routes/onboarding/step-1";
import { Route as step2Route } from "./routes/onboarding/step-2";
import { Route as step3Route } from "./routes/onboarding/step-3";
import { Route as chatRoute } from "./routes/onboarding/chat";
import { Route as uploadRoute } from "./routes/onboarding/upload";
import { Route as reviewRoute } from "./routes/onboarding/review";
import { Route as executionHubRoute } from "./routes/onboarding/execution-hub";
import { Route as statusUpdatesRoute } from "./routes/onboarding/status-updates";
import { Route as internalLayoutRoute } from "./routes/internal/__layout";
import { Route as internalIndexRoute } from "./routes/internal/index";
import { Route as internalDashboardRoute } from "./routes/internal/dashboard";
import { Route as internalPipelineRoute } from "./routes/internal/pipeline";
import { Route as internalCustomerDetailRoute } from "./routes/internal/customer/$customerId";
import { Route as internalCustomerCommsRoute } from "./routes/internal/customer/$customerId.comms";
import { Route as devShowcaseRoute } from "./routes/dev/showcase";
import { Route as devDesignSystemRoute } from "./routes/dev/design-system";
import { Route as devLegalPageRoute } from "./routes/dev/legal-page";
import { Route as devStatusPageRoute } from "./routes/dev/status-page";
import { Route as legalRoute } from "./routes/legal";

const onboardingTree = onboardingLayoutRoute.addChildren([
  welcomeRoute,
  chatRoute,
  uploadRoute,
  reviewRoute,
  step1Route,
  step2Route,
  step3Route,
  executionHubRoute,
  statusUpdatesRoute,
]);

const routeTree = rootRoute.addChildren([
  indexRoute,
  loginRoute,
  loginPasswordRoute,
  loginVerifyRoute,
  loginLockedRoute,
  loginErrorRoute,
  loginRedirectingRoute,
  loginSignedOutRoute,
  homeRoute,
  loginPasskeyRoute,
  loginNotActivatedRoute,
  loginForgotEmailRoute,
  ...activationRoutes,
  ...recoveryRoutes,
  noAccessRoute,
  accessDeniedRoute,
  legalRoute,
  onboardingTree,
  internalLayoutRoute.addChildren([
    internalIndexRoute,
    internalDashboardRoute,
    internalPipelineRoute,
    internalCustomerDetailRoute,
    internalCustomerCommsRoute,
  ]),
  devShowcaseRoute,
  // The design system gallery and its page examples exist in development builds only.
  ...(import.meta.env.DEV ? [devDesignSystemRoute, devLegalPageRoute, devStatusPageRoute] : []),
]);

export const router = createRouter({ routeTree });

// Any API call the server refuses (403) lands here, with the reference to quote.
setAccessDeniedHandler((reference) => {
  if (router.state.location.pathname === "/access-denied") return;
  void router.navigate({ to: "/access-denied", search: reference ? { ref: reference } : {} });
});

// Any API call answered 401 means the session ended: sign out (drops the cached data and the
// cookie) and land on the signed-out screen. Ignored when nobody is signed in (a 401 on a public
// screen is not an expiry), and for the calls that fail together after the first: sign-out has
// already marked the user signed out.
setUnauthorizedHandler(() => {
  if (!authProvider.isAuthenticated()) return;
  authProvider.signOut("/login/signed-out");
  // Mock mode's sign-out only clears the stored token: send the user to sign in ourselves.
  if (WEB_ENV.authProvider !== "bff") void router.navigate({ to: "/login" });
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
