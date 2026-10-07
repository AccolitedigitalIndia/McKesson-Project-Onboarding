import { createRootRoute, Outlet, redirect } from "@tanstack/react-router";
import { authProvider } from "../lib/auth";

export const Route = createRootRoute({
  beforeLoad({ location }) {
    if (!authProvider.isAuthenticated() && location.pathname !== "/login") {
      throw redirect({ to: "/login" });
    }
  },
  component: function RootLayout() {
    return <Outlet />;
  },
  notFoundComponent: function NotFound() {
    return (
      <div className="bg-page-bg flex min-h-screen items-center justify-center">
        <p className="text-text-secondary text-base">Page not found.</p>
      </div>
    );
  },
});
