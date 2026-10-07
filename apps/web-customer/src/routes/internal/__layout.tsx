import { createRoute, Outlet } from "@tanstack/react-router";
import { Route as rootRoute } from "../__root";
import { InternalShell } from "../../components/internal/InternalShell";

// Pathless layout route for /internal/*. Child routes (M1.2 dashboard, M1.3
// pipeline, M1.4 customer detail, etc.) register against this route via
// getParentRoute so they inherit the InternalShell chrome.
export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/internal",
  component: function InternalLayout() {
    return (
      <InternalShell>
        <Outlet />
      </InternalShell>
    );
  },
});
