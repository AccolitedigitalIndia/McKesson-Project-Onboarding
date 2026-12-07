// Author: Mehzabeen Malik
//
// /dev/status-page: the signed-in message page with sample content.
// Development builds only, like /dev/design-system: router.ts adds it when
// import.meta.env.DEV is true and __root.tsx lets it open without signing in.

import { createRoute, lazyRouteComponent } from "@tanstack/react-router";
import { Route as rootRoute } from "../__root";

export const Route = /* @__PURE__ */ createRoute({
  getParentRoute: () => rootRoute,
  path: "/dev/status-page",
  component: /* @__PURE__ */ lazyRouteComponent(
    () => import("../../components/dev/StatusPageExample"),
  ),
});
