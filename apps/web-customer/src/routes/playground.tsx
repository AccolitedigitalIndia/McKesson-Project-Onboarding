// /playground: the Customer Experience Playground. Opens without signing in: it is a review
// tool with sample data only, and it never calls the API.

import { createRoute, lazyRouteComponent } from "@tanstack/react-router";
import { Route as rootRoute } from "./__root";

export const PLAYGROUND_PATH = "/playground";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: PLAYGROUND_PATH,
  component: lazyRouteComponent(() =>
    import("../playground/PlaygroundPage").then((m) => ({ default: m.PlaygroundPage })),
  ),
});
