import { createRouter } from "@tanstack/react-router";
import { Route as rootRoute } from "./routes/__root";
import { Route as indexRoute } from "./routes/index";
import { Route as loginRoute } from "./routes/login";
import { Route as authCallbackRoute } from "./routes/auth-callback";
import { Route as noAccessRoute } from "./routes/no-access";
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
  authCallbackRoute,
  noAccessRoute,
  onboardingTree,
  internalLayoutRoute.addChildren([
    internalIndexRoute,
    internalDashboardRoute,
    internalPipelineRoute,
    internalCustomerDetailRoute,
    internalCustomerCommsRoute,
  ]),
  devShowcaseRoute,
]);

export const router = createRouter({ routeTree });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
