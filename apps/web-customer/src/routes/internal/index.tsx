import { createRoute, redirect } from "@tanstack/react-router";
import { Route as internalLayoutRoute } from "./__layout";

// /internal has no page of its own — the Command Center dashboard (M1.2) is
// canonical. Redirect keeps historic /internal links working.
export const Route = createRoute({
  getParentRoute: () => internalLayoutRoute,
  path: "/",
  beforeLoad() {
    throw redirect({ to: "/internal/dashboard" });
  },
  component: () => null,
});
