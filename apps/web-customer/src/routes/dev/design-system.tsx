// Author: Mehzabeen Malik
//
// /dev/design-system: the design system gallery. Development builds only:
// router.ts adds this route when import.meta.env.DEV is true, and __root.tsx
// lets it open without signing in. In a production build the route is
// dropped (both calls are marked pure and their result unused), so neither it nor
// the gallery chunk ships.

import { createRoute, lazyRouteComponent } from "@tanstack/react-router";
import { Route as rootRoute } from "../__root";

export const DESIGN_SYSTEM_PATH = "/dev/design-system";

export const Route = /* @__PURE__ */ createRoute({
  getParentRoute: () => rootRoute,
  path: DESIGN_SYSTEM_PATH,
  component: /* @__PURE__ */ lazyRouteComponent(
    () => import("../../components/dev/DesignSystemGallery"),
  ),
});
