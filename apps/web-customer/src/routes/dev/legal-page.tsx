// Author: Mehzabeen Malik
//
// /dev/legal-page: the legal page template with sample text. Development
// builds only, like /dev/design-system: router.ts adds it when
// import.meta.env.DEV is true and __root.tsx lets it open without signing in.

import { createRoute, lazyRouteComponent } from "@tanstack/react-router";
import { Route as rootRoute } from "../__root";

export const LEGAL_PAGE_EXAMPLE_PATH = "/dev/legal-page";

export const Route = /* @__PURE__ */ createRoute({
  getParentRoute: () => rootRoute,
  path: LEGAL_PAGE_EXAMPLE_PATH,
  component: /* @__PURE__ */ lazyRouteComponent(
    () => import("../../components/dev/LegalPageExample"),
  ),
});
