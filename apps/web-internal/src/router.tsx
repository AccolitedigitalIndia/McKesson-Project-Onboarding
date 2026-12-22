import {
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  notFound,
  redirect,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router";
import { useEffect } from "react";
import { authProvider } from "./auth";
import { SessionTimeoutWarning } from "./components/app/SessionTimeoutWarning";
import { BasicAuthLogin } from "./components/app/BasicAuthLogin";
import { StaffRoleGrid } from "./components/app/StaffRoleGrid";
import { UserImport } from "./components/app/UserImport";
import { ConsolePage } from "./components/console/ConsolePage";
import { CaseViewAdminPage } from "./features/caseViews/CaseViewAdminPage";
import { PermissionsAdminPage } from "./features/permissions/PermissionsAdminPage";
import { StaffStatusPage } from "./components/app/StaffStatusPage";
import {
  Button,
  ButtonAnchor,
  ButtonLink,
  AppPage,
  EmptyState,
  PageGutter,
  TextAnchor,
  TextLink,
  TextButton,
  WorkspaceLoading,
} from "@mckesson/ui";
import { InternalTopNav } from "./components/InternalTopNav";
import {
  ACCESS_DENIED,
  ADMIN_SETTINGS,
  APP_ERROR,
  LINK_UNAVAILABLE,
  NEW_TAB,
  NO_APP_ACCESS,
  NOT_FOUND,
  ROLE_PENDING,
  ROLE_RESOLUTION,
} from "./content/staffCopy";
import { CASE_VIEWS } from "./content/caseViewCopy";
import { PERMISSIONS_ADMIN } from "./content/permissionsCopy";
import { useSessionTimeout } from "./hooks/useSessionTimeout";
import {
  AccessError,
  forgetAccess,
  hasRole,
  loadAccess,
  STAFF_ROLES,
  type AccessStatus,
  type StaffAccess,
} from "./lib/access";
import { STAFF_LINKS } from "./lib/config";
import { setSessionExpiredHandler } from "./lib/queryClient";
import { useAdminSettings } from "./lib/staffApi";
import { CaseDetailsPage } from "./features/case/CaseDetailsPage";
import { parseCaseSearch } from "./features/case/search";
import { MyQueuePage, NoQueuePage } from "./features/queue/MyQueuePage";
import { landingFor, queueRolesOf, roleFromSlug } from "./features/queue/landing";
import { QUEUE_ROLES } from "./features/queue/roles";
import { parseQueueSearch } from "./features/queue/search";
import { START_ONBOARDING_PLACEHOLDER } from "./content/queueCopy";

// Reachable without a session, so the screens that never need one stay static: no access call.
// A sign-in with no role never reaches /role-pending: it gets no session and is refused at the
// failure screen with a reference. /role-pending is for someone already signed in whose role was
// taken away (the access call answers `role_pending`).
const PUBLIC_PATHS = ["/login", "/login/ba", "/auth/callback", "/role-pending"];

// Where each access status belongs.
const SCREEN_FOR: Record<AccessStatus, "/internal/dashboard" | "/no-access" | "/role-pending"> = {
  granted: "/internal/dashboard",
  no_app_access: "/no-access",
  role_pending: "/role-pending",
};

// What a refused access call (403) means to a guard: the server answered, so the session is live,
// but this person is not active, pre-provisioned staff. That is the "no access" screen, so a guard
// that gets a 403 sees the same answer as an explicit "no_app_access" (and /no-access itself,
// which also loads access, renders instead of redirecting to itself). No tenants and not super: the
// same fail-closed values the schema falls back to.
const REFUSED: StaffAccess = {
  status: "no_app_access",
  roles: [],
  name: "",
  email: "",
  tenants: [],
  is_super: false,
};

// Loads the caller's access for a guard; a dead session goes back to sign-in, a refused one is
// "no access".
async function accessOrSignIn(fresh = false): Promise<StaffAccess> {
  try {
    return await loadAccess({ fresh });
  } catch (err) {
    if (err instanceof AccessError && err.status === 401) throw redirect({ to: "/login" });
    if (err instanceof AccessError && err.status === 403) {
      forgetAccess();
      return REFUSED;
    }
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
  notFoundComponent: () => <NotFoundScreen />,
});

// 1.4 Role Resolution: shown while /api/access decides which screen applies.
function RoleResolutionScreen() {
  return <WorkspaceLoading title={ROLE_RESOLUTION.title} body={ROLE_RESOLUTION.body} />;
}

// The page that starts a customer's onboarding is not built yet: "Start Onboarding" links here
// so the route exists.
function ComingSoonPage({ copy }: { copy: { title: string; body: string; back: string } }) {
  return (
    <AppPage>
      <InternalTopNav />
      <PageGutter as="main" className="flex-1 py-12">
        <EmptyState
          title={copy.title}
          action={
            <ButtonLink to="/internal/dashboard" variant="secondary" chevron="left">
              {copy.back}
            </ButtonLink>
          }
        >
          {copy.body}
        </EmptyState>
      </PageGutter>
    </AppPage>
  );
}

function StartOnboardingPlaceholderPage() {
  return <ComingSoonPage copy={START_ONBOARDING_PLACEHOLDER} />;
}

// 1.6 No Application Access (Figma 2533:3995).
function NoAppAccessScreen() {
  return (
    <StaffStatusPage title={NO_APP_ACCESS.title} description={NO_APP_ACCESS.body}>
      <ButtonAnchor
        fullWidth
        href={STAFF_LINKS.itSupport}
        newTabLabel={NEW_TAB}
        unavailableHint={LINK_UNAVAILABLE}
      >
        {NO_APP_ACCESS.contactItSupport}
      </ButtonAnchor>
      <TextButton chevron="right" onClick={() => void authProvider.signOut()}>
        {NO_APP_ACCESS.signOut}
      </TextButton>
    </StaffStatusPage>
  );
}

// 1.7 Role Pending. Static: the BFF gives a staff member with no role no session, so normally the
// visitor has none and "Sign out" is a plain link back to the sign-in page. A visitor who does hold
// a session (a role granted since, or the page opened by hand) still gets a real sign-out, so the
// link never leaves a live session behind.
function RolePendingScreen() {
  const signedIn = authProvider.isAuthenticated();
  return (
    <StaffStatusPage title={ROLE_PENDING.title} description={ROLE_PENDING.body}>
      <ButtonAnchor
        fullWidth
        href={STAFF_LINKS.requestRole}
        newTabLabel={NEW_TAB}
        unavailableHint={LINK_UNAVAILABLE}
      >
        {ROLE_PENDING.requestRole}
      </ButtonAnchor>
      <ButtonAnchor
        fullWidth
        variant="secondary"
        href={STAFF_LINKS.itSupport}
        newTabLabel={NEW_TAB}
        unavailableHint={LINK_UNAVAILABLE}
      >
        {ROLE_PENDING.contactItSupport}
      </ButtonAnchor>
      {signedIn ? (
        <TextButton chevron="right" onClick={() => void authProvider.signOut()}>
          {ROLE_PENDING.signOut}
        </TextButton>
      ) : (
        <TextAnchor variant="secondary" chevron="right" newTab={false} href={STAFF_LINKS.signIn}>
          {ROLE_PENDING.signOut}
        </TextAnchor>
      )}
    </StaffStatusPage>
  );
}

// 1.8 Access Denied.
function AccessDeniedScreen() {
  const navigate = useNavigate();
  return (
    <StaffStatusPage title={ACCESS_DENIED.title} description={ACCESS_DENIED.body}>
      <Button fullWidth onClick={() => void navigate({ to: "/internal/dashboard" })}>
        {ACCESS_DENIED.back}
      </Button>
      <p className="type-body-m text-(--status-card-body)">
        {ACCESS_DENIED.mistakePrefix}{" "}
        <TextAnchor variant="inline" href={STAFF_LINKS.itSupport} newTabLabel={NEW_TAB}>
          {ACCESS_DENIED.contactItSupport}
        </TextAnchor>
      </p>
    </StaffStatusPage>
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
        <p className="mt-4 text-sm">
          <TextLink to="/internal/admin/case-views">{CASE_VIEWS.open}</TextLink>
          {" · "}
          <TextLink to="/internal/admin/permissions">{PERMISSIONS_ADMIN.open}</TextLink>
        </p>
        <StaffRoleGrid />
        <UserImport />
      </main>
    </div>
  );
}

function CaseViewsPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <InternalTopNav />
      <main className="text-slate mx-auto w-full max-w-5xl flex-1 px-6 py-10">
        <p className="text-sm">
          <TextLink to="/internal/admin">{CASE_VIEWS.back}</TextLink>
        </p>
        <h1 className="mt-2 text-2xl font-semibold">{CASE_VIEWS.title}</h1>
        <p className="text-slate-80 mt-2 text-sm">{CASE_VIEWS.intro}</p>
        <CaseViewAdminPage />
      </main>
    </div>
  );
}

function PermissionsPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <InternalTopNav />
      <main className="text-slate mx-auto w-full max-w-5xl flex-1 px-6 py-10">
        <p className="text-sm">
          <TextLink to="/internal/admin">{PERMISSIONS_ADMIN.back}</TextLink>
        </p>
        <h1 className="mt-2 text-2xl font-semibold">{PERMISSIONS_ADMIN.title}</h1>
        <p className="text-slate-80 mt-2 text-sm">{PERMISSIONS_ADMIN.intro}</p>
        <PermissionsAdminPage />
      </main>
    </div>
  );
}

// Unexpected failures (e.g. the access check cannot reach the server).
function ErrorScreen({ reset }: { reset: () => void }) {
  return (
    <StaffStatusPage title={APP_ERROR.title} description={APP_ERROR.body}>
      <Button fullWidth onClick={reset}>
        {APP_ERROR.retry}
      </Button>
    </StaffStatusPage>
  );
}

function NotFoundScreen() {
  const navigate = useNavigate();
  return (
    <StaffStatusPage title={NOT_FOUND.title} description={NOT_FOUND.body}>
      <Button fullWidth onClick={() => void navigate({ to: "/internal/dashboard" })}>
        {NOT_FOUND.back}
      </Button>
    </StaffStatusPage>
  );
}

// The shared email screen (0.1) lives in the customer app.
function LoginRedirect() {
  useEffect(() => {
    window.location.replace(STAFF_LINKS.signIn);
  }, []);
  return null;
}

export const routeTree = rootRoute.addChildren([
  // After sign-in: each role lands on its own dashboard (see features/queue/landing.ts).
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/",
    async beforeLoad() {
      const access = await accessOrSignIn();
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      throw redirect(landingFor(access));
    },
    pendingMs: 0,
    pendingMinMs: 400,
    pendingComponent: RoleResolutionScreen,
  }),
  // /internal/dashboard with no role named: on to the person's own dashboard (their first
  // role), or Admin settings for an administrator with no dashboard role. Someone with neither
  // stays here, on the "no queue" page.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/dashboard",
    async beforeLoad() {
      const access = await accessOrSignIn();
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      const landing = landingFor(access);
      if (landing.to !== "/internal/dashboard") throw redirect(landing);
      return { access };
    },
    pendingComponent: RoleResolutionScreen,
    component: NoQueuePage,
  }),
  // 1.5 Command Center "My Queue": one address per role, e.g.
  // /internal/dashboard/onboarding-specialist. An address that names no role is "page not found";
  // one that names a role the person does not hold is "access denied" (1.8). The server checks
  // the same thing on every queue call. Tab, filters, search, sort and view live in the URL.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/dashboard/$role",
    validateSearch: parseQueueSearch,
    async beforeLoad({ params }) {
      const access = await accessOrSignIn();
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      const role = roleFromSlug(params.role, QUEUE_ROLES);
      if (!role) throw notFound();
      if (!queueRolesOf(access).includes(role)) throw redirect({ to: "/access-denied" });
      return { access, role };
    },
    pendingComponent: RoleResolutionScreen,
    component: MyQueuePage,
  }),
  // Case Details: one case, opened in one of the person's roles (?role=, as in the dashboard's
  // address). A role the person does not hold is "access denied" (1.8); the server checks the
  // same thing, and that the role may see the case, on the case call. The open section (?tab=)
  // lives in the URL too.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/cases/$caseId",
    validateSearch: parseCaseSearch,
    async beforeLoad({ search }) {
      const access = await accessOrSignIn();
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      if (search.role && !roleFromSlug(search.role, queueRolesOf(access)))
        throw redirect({ to: "/access-denied" });
      return { access };
    },
    pendingComponent: RoleResolutionScreen,
    component: CaseDetailsPage,
  }),
  // Where "Start Onboarding" on the dashboard leads: start the customer's onboarding.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/cases/$caseId/start",
    async beforeLoad() {
      const access = await accessOrSignIn();
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
    },
    pendingComponent: RoleResolutionScreen,
    component: StartOnboardingPlaceholderPage,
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
  // The Workflow Test Console (dev and QA). The route does not decide by role label: the access
  // data holds labels, not the permissions (roles.manage, wf_runner.access) the BFF checks, so a
  // label test here could lock out or admit the wrong person. Any signed-in, granted staff member
  // opens the page, and the first call shows "not allowed" (403) or "not enabled" (404). The nav
  // entry is hidden by label (canUseWfConsole): a convenience, never the control.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/admin/console",
    async beforeLoad() {
      const access = await accessOrSignIn(true);
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
    },
    pendingComponent: RoleResolutionScreen,
    component: ConsolePage,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/admin/case-views",
    async beforeLoad() {
      const access = await accessOrSignIn(true);
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      if (!hasRole(access, STAFF_ROLES.admin)) throw redirect({ to: "/access-denied" });
    },
    pendingComponent: RoleResolutionScreen,
    component: CaseViewsPage,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/internal/admin/permissions",
    async beforeLoad() {
      const access = await accessOrSignIn(true);
      if (access.status !== "granted") throw redirect({ to: SCREEN_FOR[access.status] });
      if (!hasRole(access, STAFF_ROLES.admin)) throw redirect({ to: "/access-denied" });
    },
    pendingComponent: RoleResolutionScreen,
    component: PermissionsPage,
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
    component: RolePendingScreen,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/access-denied",
    component: AccessDeniedScreen,
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/login", component: LoginRedirect }),
  // Dev and QA only (ADR-0009): email + password sign-in, opened by typing the address.
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/login/ba",
    beforeLoad() {
      // Already signed in: nothing to do here (the same as the customer app's page).
      if (authProvider.isAuthenticated()) throw redirect({ to: "/" });
    },
    component: BasicAuthLogin,
  }),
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

// A 401 on any call (see lib/queryClient): the cached data is already gone; go to sign-in.
setSessionExpiredHandler(() => void router.navigate({ to: "/login" }));

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
