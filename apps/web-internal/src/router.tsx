import {
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  redirect,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router";
import { useEffect } from "react";
import { authProvider } from "./auth";
import { SessionTimeoutWarning } from "./components/app/SessionTimeoutWarning";
import { StaffCard, StaffPageShell } from "./components/app/StaffPageShell";
import { Button, ButtonLink, Spinner, TextButton, TextLink } from "./components/app/ui";
import { DashboardHero } from "./components/DashboardHero";
import { InternalTopNav } from "./components/InternalTopNav";
import {
  ACCESS_DENIED,
  ADMIN_SETTINGS,
  APP_ERROR,
  NO_APP_ACCESS,
  ROLE_PENDING,
  ROLE_RESOLUTION,
} from "./content/staffCopy";
import { useSessionTimeout } from "./hooks/useSessionTimeout";
import {
  AccessError,
  forgetAccess,
  hasRole,
  loadAccess,
  STAFF_ROLES,
  type AccessStatus,
} from "./lib/access";
import { STAFF_LINKS } from "./lib/config";
import { useAdminSettings } from "./lib/staffApi";
import { MOCK_DASHBOARD } from "./lib/mockDashboardData";

const PUBLIC_PATHS = ["/login", "/auth/callback"];

// Where each access status belongs.
const SCREEN_FOR: Record<AccessStatus, "/internal/dashboard" | "/no-access" | "/role-pending"> = {
  granted: "/internal/dashboard",
  no_app_access: "/no-access",
  role_pending: "/role-pending",
};

// Loads the caller's access for a guard; a dead session goes back to sign-in.
async function accessOrSignIn(fresh = false) {
  try {
    return await loadAccess({ fresh });
  } catch (err) {
    if (err instanceof AccessError && err.status === 401) throw redirect({ to: "/login" });
    throw err;
  }
}

// 1.9a/1.9b: warn before the idle timeout, then sign out to the customer app's
// "You've been signed out" screen.
function SessionTimeout() {
  const path = useRouterState({ select: (s) => s.location.pathname });
  const enabled = authProvider.isAuthenticated() && !PUBLIC_PATHS.includes(path);
  const toSignedOut = () => authProvider.signOut(STAFF_LINKS.signedOut);
  const { state, stayActive } = useSessionTimeout(enabled, toSignedOut);
  if (!enabled || state.phase !== "warning") return null;
  return (
    <SessionTimeoutWarning
      secondsLeft={state.secondsLeft}
      onStay={stayActive}
      onSignOut={toSignedOut}
    />
  );
}

const rootRoute = createRootRoute({
  beforeLoad({ location }) {
    if (!authProvider.isAuthenticated() && !PUBLIC_PATHS.includes(location.pathname)) {
      throw redirect({ to: "/login" });
    }
  },
  component: () => (
    <>
      <Outlet />
      <SessionTimeout />
    </>
  ),
  notFoundComponent: () => <p>Page not found.</p>,
});

// 1.4 Role Resolution: shown while /api/access decides which screen applies.
function RoleResolutionScreen() {
  return (
    <StaffPageShell>
      <StaffCard title={ROLE_RESOLUTION.title}>
        <Spinner />
        <p role="status" className="text-slate-80 text-sm leading-6">
          {ROLE_RESOLUTION.body}
        </p>
      </StaffCard>
    </StaffPageShell>
  );
}

// 1.5 Command Center landing (ported from web-customer /internal/dashboard).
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

// 1.6 No Application Access.
function NoAppAccessScreen() {
  return (
    <StaffPageShell>
      <StaffCard title={NO_APP_ACCESS.title}>
        <p className="text-slate-80 text-sm leading-6">{NO_APP_ACCESS.body}</p>
        <ButtonLink href={STAFF_LINKS.itSupport}>{NO_APP_ACCESS.contactItSupport}</ButtonLink>
        <TextButton onClick={() => authProvider.signOut()}>{NO_APP_ACCESS.signOut}</TextButton>
      </StaffCard>
    </StaffPageShell>
  );
}

// 1.7 Role Pending.
function RolePendingScreen() {
  return (
    <StaffPageShell>
      <StaffCard title={ROLE_PENDING.title}>
        <p className="text-slate-80 text-sm leading-6">{ROLE_PENDING.body}</p>
        <ButtonLink href={STAFF_LINKS.requestRole}>{ROLE_PENDING.requestRole}</ButtonLink>
        <ButtonLink href={STAFF_LINKS.itSupport} variant="secondary">
          {ROLE_PENDING.contactItSupport}
        </ButtonLink>
        <TextButton onClick={() => authProvider.signOut()}>{ROLE_PENDING.signOut}</TextButton>
      </StaffCard>
    </StaffPageShell>
  );
}

// 1.8 Access Denied.
function AccessDeniedScreen() {
  const navigate = useNavigate();
  return (
    <StaffPageShell>
      <StaffCard title={ACCESS_DENIED.title}>
        <p className="text-slate-80 text-sm leading-6">{ACCESS_DENIED.body}</p>
        <Button onClick={() => void navigate({ to: "/internal/dashboard" })}>
          {ACCESS_DENIED.back}
        </Button>
        <p className="flex flex-wrap items-center justify-center gap-x-1.5 text-sm">
          <span>{ACCESS_DENIED.mistakePrefix}</span>
          <TextLink href={STAFF_LINKS.itSupport}>{ACCESS_DENIED.contactItSupport}</TextLink>
        </p>
      </StaffCard>
    </StaffPageShell>
  );
}

// Admin settings: admin role only. The guard checks access first; the server
// re-checks on the API call and a 403 still lands on 1.8.
function AdminSettingsPage() {
  const navigate = useNavigate();
  const settings = useAdminSettings();
  useEffect(() => {
    const error = settings.error;
    if (!(error instanceof AccessError)) return;
    if (error.status === 403) {
      forgetAccess(); // the role changed: re-read access everywhere
      void navigate({ to: "/access-denied" });
    } else if (error.status === 401) {
      void navigate({ to: "/login" });
    }
  }, [settings.error, navigate]);
  return (
    <div className="flex min-h-screen flex-col">
      <InternalTopNav />
      <main className="text-slate mx-auto w-full max-w-5xl flex-1 px-6 py-10">
        <h1 className="text-2xl font-semibold">{ADMIN_SETTINGS.title}</h1>
        {settings.isPending ? (
          <p role="status" className="text-slate-80 mt-2 text-sm">
            {ADMIN_SETTINGS.loading}
          </p>
        ) : settings.isError ? (
          <div className="mt-2 flex items-center gap-3">
            <p role="alert" className="text-error-text text-sm">
              {ADMIN_SETTINGS.loadFailed}
            </p>
            <TextButton onClick={() => void settings.refetch()}>{ADMIN_SETTINGS.retry}</TextButton>
          </div>
        ) : (
          <p className="text-slate-80 mt-2 text-sm">{settings.data.note ?? ADMIN_SETTINGS.body}</p>
        )}
      </main>
    </div>
  );
}

// Unexpected failures (e.g. the access check cannot reach the server).
function ErrorScreen({ reset }: { reset: () => void }) {
  return (
    <StaffPageShell>
      <StaffCard title={APP_ERROR.title}>
        <p className="text-slate-80 text-sm leading-6">{APP_ERROR.body}</p>
        <Button onClick={reset}>{APP_ERROR.retry}</Button>
      </StaffCard>
    </StaffPageShell>
  );
}

// The shared email screen (0.1) lives in the customer app.
function LoginRedirect() {
  useEffect(() => {
    window.location.replace(STAFF_LINKS.signIn);
  }, []);
  return null;
}

const routeTree = rootRoute.addChildren([
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/",
    async beforeLoad() {
      const access = await accessOrSignIn();
      throw redirect({ to: SCREEN_FOR[access.status] });
    },
    pendingMs: 0,
    pendingMinMs: 400,
    pendingComponent: RoleResolutionScreen,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/dashboard",
    async beforeLoad() {
      const access = await accessOrSignIn();
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
    },
    pendingComponent: RoleResolutionScreen,
    component: DashboardPage,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/admin",
    async beforeLoad() {
      const access = await accessOrSignIn(true);
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      if (!hasRole(access, STAFF_ROLES.admin)) throw redirect({ to: "/access-denied" });
    },
    pendingComponent: RoleResolutionScreen,
    component: AdminSettingsPage,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/no-access",
    async beforeLoad() {
      const access = await accessOrSignIn(true);
      if (access.status !== "no_app_access") throw redirect({ to: SCREEN_FOR[access.status] });
    },
    component: NoAppAccessScreen,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/role-pending",
    async beforeLoad() {
      const access = await accessOrSignIn(true);
      if (access.status !== "role_pending") throw redirect({ to: SCREEN_FOR[access.status] });
    },
    component: RolePendingScreen,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/access-denied",
    component: AccessDeniedScreen,
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/login", component: LoginRedirect }),
  // Okta returns to /auth/callback, which the Vite proxy sends to bff-internal;
  // if it ever reaches the SPA, start again.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/auth/callback",
    component: LoginRedirect,
  }),
]);

export const router = createRouter({
  routeTree,
  defaultErrorComponent: ({ reset }) => <ErrorScreen reset={reset} />,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
