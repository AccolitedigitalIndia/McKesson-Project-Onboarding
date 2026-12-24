import type {
  IncomingPractice,
  QueueCase,
  QueueStaffMember,
  StaffAccess,
} from "@mckesson/api-types";
import { staffRolesIn } from "@mckesson/api-types";
import {
  Alert,
  AppPage,
  Button,
  DataTable,
  EmptyState,
  Skeleton,
  TabDescription,
  Tabs,
  tabId,
  PageGutter,
  Pagination,
  TextButton,
} from "@mckesson/ui";
import { getRouteApi, useNavigate, useRouter } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { InternalTopNav } from "../../components/InternalTopNav";
import { ACTIONS, COLUMNS, QUEUE, TAB_LABELS } from "../../content/queueCopy";
import { forgetAccess, loadAccess } from "../../lib/access";
import { QueueApiError, useCaseAction, useChooseView, useRoleQueue } from "../../lib/queueApi";
import { DetailsLink, RowActions, rowCallToAction } from "./CaseActions";
import { AssignOwnerDrawer } from "./CaseDialogs";
import { CaseSummary } from "./CaseSummary";
import { buildColumn, INCOMING_COLUMNS, sortIncoming } from "./columns";
import { FilterDrawer } from "./FilterDrawer";
import {
  applyFilters,
  filterNames,
  searchCases,
  sortCases,
  surfaceFirst,
  type StatusContext,
} from "./filters";
import { queueRolesOf } from "./landing";
import { clockTime } from "./format";
import { IncomingCards, QueueCards } from "./QueueCards";
import { QueueHero } from "./QueueHero";
import { QueueToolbar } from "./QueueToolbar";
import { endReturn, rememberQueue, returningTo } from "./returnTo";
import {
  applyTarget,
  queueData,
  ROLE_CONFIG,
  type FilterApply,
  type QueueRole,
  type TabConfig,
} from "./roles";
import { activeFilters, FILTER_KEYS, type QueueFilters, type QueueSearch } from "./search";

const route = getRouteApi("/internal/dashboard");

const STAGE_ROLES: QueueRole[] = ["credit.specialist", "gpo.specialist", "mdm.specialist"];
const PANEL_ID = "queue-panel";
const PAGE_SIZE = 10;
const TAB_PREFIX = "queue-tab";

function pickFilters(search: QueueSearch): QueueFilters {
  return Object.fromEntries(
    FILTER_KEYS.map((k) => [k, search[k]]).filter(([, v]) => v !== undefined),
  );
}

interface Notice {
  type: "success" | "error";
  text: string;
}

/** The dashboard of the role the person works in. Switching role starts a fresh page, so nothing of
 * the other role's (open rows, a notice, an open drawer, the page number) carries over. Someone
 * with no dashboard role gets the "no queue" page. */
export function MyQueuePage() {
  const { role }: { role: QueueRole | null } = route.useRouteContext();
  return role ? <RoleQueuePage key={role} /> : <NoQueuePage />;
}

function RoleQueuePage() {
  // The route has already read the role the person works in from their access (`current_role`).
  const { access, role }: { access: StaffAccess; role: QueueRole } = route.useRouteContext();
  const search = route.useSearch();
  const navigate = useNavigate();
  const router = useRouter();
  const chooseView = useChooseView();
  const panel = useRef<HTMLDivElement>(null);

  const queueRoles = queueRolesOf(access);
  const here = { to: "/internal/dashboard" } as const;

  const query = useRoleQueue(role);
  // A 403 means this person may no longer see the queue: nothing loaded before is shown (no hero,
  // tabs, rows or drawers), only the failure and its reference. Any other failed refresh keeps the
  // last rows on screen.
  const forbidden = query.error?.status === 403;
  const queue = forbidden ? undefined : query.data;
  const action = useCaseAction();
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // Back to page 1 whenever what is listed changes (not for the List / Cards switch). The page
  // number is kept with the list it belongs to, so a new list starts at 1 with no extra render.
  const listKey = JSON.stringify({ ...search, view: undefined });
  // Coming back from a case to the view it was opened from: the same page of the list and the
  // same scroll position (see returnTo.ts).
  const [returned] = useState(() => returningTo(role, search));
  const [paging, setPaging] = useState(() =>
    returned ? { list: listKey, page: returned.page } : { list: "", page: 1 },
  );
  const [assignCase, setAssignCase] = useState<QueueCase | null>(null);
  const [assignError, setAssignError] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);

  const data = useMemo(() => (queue ? queueData(queue) : null), [queue]);
  const page = paging.list === listKey ? paging.page : 1;
  const setPage = (p: number) => setPaging({ list: listKey, page: p });
  // Keep the dashboard's place up to date for the case page's way back.
  const scrollY = useRef(returned?.scrollY ?? 0);
  const placeNow = useRef({ role, search, page });
  useEffect(() => {
    placeNow.current = { role, search, page };
    rememberQueue({ ...placeNow.current, scrollY: scrollY.current });
  });
  useEffect(() => {
    endReturn();
    const onScroll = () => {
      scrollY.current = window.scrollY;
      rememberQueue({ ...placeNow.current, scrollY: scrollY.current });
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  // Scroll back to where the list was left, once its rows are on screen.
  const loaded = !!query.data;
  const restored = useRef(false);
  useEffect(() => {
    if (!returned || !loaded || restored.current) return;
    restored.current = true;
    window.scrollTo(0, returned.scrollY);
  }, [returned, loaded]);
  // The queue answers for the role the server has saved. If it is not the one this page was opened
  // for (another tab switched role), read access again: the page then follows the saved role.
  const answeredFor = query.data?.role;
  useEffect(() => {
    if (!answeredFor || answeredFor === role) return;
    void loadAccess({ fresh: true })
      .then(() => router.invalidate())
      .catch(() => {});
  }, [answeredFor, role, router]);
  // A 403 from the queue: re-read access once for that error. If the role is gone, the landing
  // rule sends the person where they now belong. If they still hold it (no staff record, a
  // missing permission), going anywhere would only come back here, so the page stays and shows
  // the failure with its support reference.
  const handled403 = useRef(0);
  const errorAt = query.errorUpdatedAt;
  useEffect(() => {
    if (!forbidden || handled403.current === errorAt) return;
    handled403.current = errorAt;
    let current = true;
    void loadAccess({ fresh: true })
      .then((fresh) => {
        if (current && !queueRolesOf(fresh).includes(role)) void navigate({ to: "/" });
      })
      .catch(() => {}); // access could not be re-read: the queue's own error is on the page
    return () => {
      current = false;
    };
  }, [forbidden, errorAt, role, navigate]);
  const name = access.name || queue?.me.name || "";

  const config = ROLE_CONFIG[role];
  // The server sends only the tabs this person's permissions allow (a tab of other people's
  // cases needs a team permission), so a tab it left out is not offered here either.
  const tabs = useMemo(() => {
    if (!queue) return config.tabs;
    const sent = new Set(queue.tabs.map((t) => t.id));
    const allowed = config.tabs.filter((t) => sent.has(t.id));
    return allowed.length ? allowed : config.tabs.slice(0, 1);
  }, [config, queue]);
  const firstTab = tabs[0]!;
  const tab = tabs.find((t) => t.id === search.tab) ?? firstTab;
  const archiveTab = tabs.find((t) => t.archive);
  const visibleTabs = tabs.filter((t) => !t.archive);
  const filters = pickFilters(search);
  const view = search.view ?? "list";
  const ageLabel = tab.ageLabel ?? COLUMNS.age;

  const ctxFor = (
    t: TabConfig,
  ): StatusContext & { hasOwner: boolean; hasBlocker: boolean; ageLabel: string } => ({
    usesStage: STAGE_ROLES.includes(role),
    archive: !!t.archive,
    hasOwner: t.columns.some((k) => k === "owner" || k === "ownerAct" || k === "onboardingOwner"),
    hasBlocker: t.columns.includes("blocker"),
    ageLabel: t.ageLabel ?? COLUMNS.age,
  });
  const statusCtx = ctxFor(tab);

  const base = data && !tab.incoming ? data.tab(tab.id) : [];
  const rows = surfaceFirst(
    sortCases(
      applyFilters(searchCases(base, search.q), filters, statusCtx),
      search.sort,
      search.dir,
    ),
    tab.surface,
  );
  const incoming: IncomingPractice[] =
    tab.incoming && data
      ? sortIncoming(searchCases(data.incoming, search.q), search.sort, search.dir)
      : [];
  const filtered = !!search.q || activeFilters(filters).length > 0;

  // Bumped by every change to the list that does not come from the search box (a tab, Clear
  // all, a hero card), so the toolbar drops a search it has not applied yet.
  const [resets, setResets] = useState(0);

  function setSearch(patch: Partial<QueueSearch>, replace = true, fromSearchBox = false) {
    if (!fromSearchBox && ("tab" in patch || "q" in patch)) setResets((n) => n + 1);
    void navigate({
      ...here,
      search: (prev: QueueSearch) => {
        const next: QueueSearch = { ...prev, ...patch };
        for (const k of Object.keys(next) as (keyof QueueSearch)[])
          if (next[k] === undefined) delete next[k];
        return next;
      },
      replace,
      // The page stays where it is: switching List / Cards, a tab, a sort or a search changes
      // what the list shows, not where the person is looking.
      resetScroll: false,
    });
  }

  function apply(a: FilterApply) {
    setResets((n) => n + 1);
    const target = applyTarget(a, tab, firstTab);
    void navigate({
      ...here,
      search: {
        view: search.view,
        tab: target === firstTab.id ? undefined : target,
        ...a.filters,
      },
      resetScroll: false, // the list is scrolled into view just below
    });
    requestAnimationFrame(() =>
      panel.current?.scrollIntoView({ behavior: "smooth", block: "start" }),
    );
  }

  function onSort(key: string) {
    const current = search.sort ?? (tab.incoming ? "arrival" : "priority");
    const dir = current === key && (search.dir ?? "asc") === "asc" ? "desc" : "asc";
    setSearch({ sort: key, dir });
  }

  function report(err: unknown, fallback = ACTIONS.failed) {
    const e = err instanceof QueueApiError ? err : null;
    if (e?.status === 403) {
      // Refused: say so (with the reference) and re-read access and the queue. If the role is
      // gone, the queue's own 403 handling takes the person where they now belong.
      forgetAccess();
      void query.refetch();
      setNotice({
        type: "error",
        text: e.reference
          ? `${ACTIONS.notPermitted} ${QUEUE.reference(e.reference)}`
          : ACTIONS.notPermitted,
      });
      return;
    }
    const text =
      e?.status === 409
        ? ACTIONS.notAllowed
        : e?.reference
          ? `${fallback} ${QUEUE.reference(e.reference)}`
          : fallback;
    setNotice({ type: "error", text });
  }

  function onAssign(c: QueueCase, owner: QueueStaffMember) {
    setAssignError(null);
    action.mutate(
      { kind: "assign", caseId: c.id, ownerId: owner.id },
      {
        onSuccess: () => {
          setAssignCase(null);
          setNotice({ type: "success", text: ACTIONS.assigned(c.practice, owner.name) });
        },
        onError: (e) => {
          // The case changed, or the caller may no longer do this: nothing to retry, so close
          // and say why. Anything else (the network, the server) keeps the drawer and the
          // choice for another try.
          const status = e instanceof QueueApiError ? e.status : 0;
          if (status === 403 || status === 404 || status === 409) {
            setAssignCase(null);
            report(e);
          } else {
            setAssignError(
              e instanceof QueueApiError && e.reference
                ? `${ACTIONS.assignFailed} ${QUEUE.reference(e.reference)}`
                : ACTIONS.assignFailed,
            );
          }
        },
      },
    );
  }

  const columns = tab.columns.map((k) => buildColumn(k, { role, onAssign: setAssignCase }));
  const hero = data ? config.hero(data) : null;
  // A failed background refresh keeps the rows on screen; a first load failure, or a 403 at any
  // time, replaces them.
  const error = queue ? null : query.error;
  const refreshFailed = !!queue && !!query.error;

  const toggle = (c: QueueCase) =>
    setExpanded((s) => {
      const next = new Set(s);
      if (next.has(c.id)) next.delete(c.id);
      else next.add(c.id);
      return next;
    });

  const total = tab.incoming ? (data?.incoming.length ?? 0) : base.length;
  const shown = tab.incoming ? incoming.length : rows.length;
  // Ten rows a page (Figma Table Pagination). A new tab, filter, search or sort starts at page 1.
  const pageCount = Math.max(1, Math.ceil(shown / PAGE_SIZE));
  const current = Math.min(page, pageCount);
  const from = shown ? (current - 1) * PAGE_SIZE + 1 : 0;
  const to = Math.min(shown, current * PAGE_SIZE);
  const pageRows = rows.slice(from - 1, to);
  const pageIncoming = incoming.slice(from - 1, to);
  const noun = tab.noun ?? "cases";
  const staleShown = !!queue?.source.stale;
  const hasAlerts = staleShown || refreshFailed || !!notice;

  return (
    <AppPage>
      <InternalTopNav role={role} />
      <main className="flex-1">
        <QueueHero
          name={name}
          role={role}
          queueRoles={queueRoles}
          onRoleChange={(r) =>
            chooseView.mutate(r, {
              // The server now keeps the choice: re-read access (`current_role`) and reload the
              // route, which opens the other role's dashboard in the same address.
              onSuccess: () =>
                loadAccess({ fresh: true })
                  .then(() => router.invalidate())
                  .catch(() => setNotice({ type: "error", text: QUEUE.viewFailed })),
              onError: () => setNotice({ type: "error", text: QUEUE.viewFailed }),
            })
          }
          hero={hero}
          loading={query.isPending}
          showBanner={!!data && data.tab(firstTab.id).length > 0}
          onApply={apply}
        />

        <PageGutter ref={panel} className="scroll-mt-4 pb-20">
          {/* Alerts sit right under the hero, above the tabs and filters: 48px from the hero, 32px between each block below. */}
          <div className={hasAlerts ? "mt-12" : undefined}>
            {queue?.source.stale && (
              <Alert
                type="warning"
                title={QUEUE.staleTitle}
                actions={
                  <TextButton onClick={() => void query.refetch()}>{QUEUE.retrySync}</TextButton>
                }
              >
                {QUEUE.staleBody(
                  queue.source.lastSyncedAt ? clockTime(queue.source.lastSyncedAt) : "",
                )}
              </Alert>
            )}

            {refreshFailed && (
              <div className={staleShown ? "mt-6" : undefined}>
                <Alert
                  type="warning"
                  title={QUEUE.refreshFailed}
                  actions={
                    <TextButton onClick={() => void query.refetch()}>{QUEUE.retry}</TextButton>
                  }
                />
              </div>
            )}

            {/* Always in the page, so a screen reader announces a notice added to it. The 24px
                between alerts sits on the alert, not on the region, which stays empty (no height)
                until a notice arrives. */}
            <div aria-live="polite">
              {notice && (
                <div className={staleShown || refreshFailed ? "mt-6" : undefined}>
                  <Alert type={notice.type} title={notice.text}>
                    <TextButton onClick={() => setNotice(null)}>{ACTIONS.dismiss}</TextButton>
                  </Alert>
                </div>
              )}
            </div>
          </div>

          {visibleTabs.length > 1 ? (
            <Tabs
              className={hasAlerts ? "mt-8" : "mt-12"}
              label={QUEUE.tabsLabel}
              idPrefix={TAB_PREFIX}
              panelId={PANEL_ID}
              value={tab.archive ? firstTab.id : tab.id}
              onChange={(id) =>
                setSearch(
                  { ...emptyFilters(), q: undefined, tab: id === firstTab.id ? undefined : id },
                  // Replaces the history entry: the arrow keys move through the tabs, and each
                  // step must not become a page to go Back through.
                  true,
                )
              }
              items={visibleTabs.map((t) => ({
                id: t.id,
                label: TAB_LABELS[t.id],
                count: data
                  ? t.incoming
                    ? data.incoming.length
                    : data.tab(t.id).length
                  : undefined,
              }))}
            />
          ) : (
            // With the 32px above the toolbar, 48px from the hero to the filters (the alerts, when
            // shown, already carry the 48px).
            !hasAlerts && <div className="h-4" />
          )}

          <div
            id={PANEL_ID}
            role={visibleTabs.length > 1 ? "tabpanel" : "region"}
            aria-labelledby={
              visibleTabs.length > 1
                ? tabId(TAB_PREFIX, tab.archive ? firstTab.id : tab.id)
                : undefined
            }
            aria-label={visibleTabs.length > 1 ? undefined : TAB_LABELS[tab.id]}
          >
            {tab.description && <TabDescription>{tab.description}</TabDescription>}

            <div className="mt-8">
              <QueueToolbar
                filters={filters}
                search={search.q ?? ""}
                view={view}
                ageLabel={ageLabel}
                names={filterNames(base, statusCtx)}
                showingArchived={!!tab.archive}
                canFilter={!tab.incoming}
                onOpenFilters={() => setFiltersOpen(true)}
                resetKey={`${role}:${tab.id}:${resets}`}
                onSearch={(q) => setSearch({ q: q || undefined }, true, true)}
                onView={(v) => setSearch({ view: v === "list" ? undefined : v })}
                onRemove={(k, value) => {
                  const v = search[k];
                  const rest = Array.isArray(v) ? v.filter((x) => x !== value) : [];
                  setSearch({ [k]: rest.length ? rest : undefined });
                }}
                onLeaveArchive={() => setSearch({ ...emptyFilters(), tab: undefined })}
                onClear={() =>
                  setSearch({
                    ...emptyFilters(),
                    q: undefined,
                    tab: tab.archive ? undefined : search.tab,
                  })
                }
              />
            </div>

            <div className="mt-8">
              {query.isPending ? (
                <div aria-busy="true" className="flex flex-col gap-2">
                  <span className="sr-only">{QUEUE.loading}</span>
                  {Array.from({ length: 6 }, (_, i) => (
                    <Skeleton key={i} className="h-12" />
                  ))}
                </div>
              ) : error ? (
                <EmptyState
                  title={QUEUE.loadFailed}
                  action={<Button onClick={() => void query.refetch()}>{QUEUE.retry}</Button>}
                >
                  {error.reference ? QUEUE.reference(error.reference) : null}
                </EmptyState>
              ) : shown === 0 ? (
                total === 0 ? (
                  <EmptyState title={tab.empty[0]}>{tab.empty[1]}</EmptyState>
                ) : (
                  <EmptyState
                    title={QUEUE.noMatchTitle}
                    action={
                      <Button onClick={() => setSearch({ ...emptyFilters(), q: undefined })}>
                        {QUEUE.clearAllFilters}
                      </Button>
                    }
                  />
                )
              ) : tab.incoming ? (
                view === "cards" ? (
                  <IncomingCards
                    items={pageIncoming}
                    columns={INCOMING_COLUMNS}
                    label={QUEUE.tableLabel(TAB_LABELS[tab.id])}
                  />
                ) : (
                  <DataTable
                    label={QUEUE.tableLabel(TAB_LABELS[tab.id])}
                    columns={INCOMING_COLUMNS}
                    rows={pageIncoming}
                    rowKey={(p) => p.id}
                    sort={
                      search.sort ? { key: search.sort, direction: search.dir ?? "asc" } : undefined
                    }
                    onSort={onSort}
                  />
                )
              ) : view === "cards" ? (
                <QueueCards
                  cases={pageRows}
                  columns={columns}
                  label={QUEUE.tableLabel(TAB_LABELS[tab.id])}
                />
              ) : (
                <DataTable
                  label={QUEUE.tableLabel(TAB_LABELS[tab.id])}
                  columns={columns}
                  rows={pageRows}
                  rowKey={(c) => c.id}
                  sort={{ key: search.sort ?? "priority", direction: search.dir ?? "asc" }}
                  onSort={onSort}
                  expansion={{
                    isExpanded: (c) => expanded.has(c.id),
                    onToggle: toggle,
                    label: (c) => c.practice,
                    title: (c) => c.practice,
                    action: (c) => <DetailsLink c={c} label="full" />,
                    // The open row shows the panel in place of its cells: all of them, not only
                    // the columns hidden for lack of space.
                    render: (c) => <CaseSummary c={c} columns={columns} />,
                  }}
                  rowAction={(c) => <RowActions c={c} />}
                  rowOverlay={rowCallToAction}
                />
              )}
            </div>

            {!query.isPending && !error && shown > 0 && (
              <Pagination
                className="mt-8"
                page={current}
                pageCount={pageCount}
                onPageChange={setPage}
                summary={`${QUEUE.showing(from, to, shown, noun)}${filtered ? QUEUE.filtered : ""}`}
                ofPages={QUEUE.ofPages}
                pageLabel={QUEUE.page}
                previousLabel={QUEUE.previousPage}
                nextLabel={QUEUE.nextPage}
              />
            )}
          </div>
        </PageGutter>
      </main>

      <FilterDrawer
        open={filtersOpen && !forbidden}
        onClose={() => setFiltersOpen(false)}
        base={data && !tab.archive ? base : data ? data.tab(firstTab.id) : []}
        archived={archiveTab && data ? data.tab(archiveTab.id) : undefined}
        showingArchived={!!tab.archive}
        ctx={ctxFor(tab.archive ? firstTab : tab)}
        archivedCtx={archiveTab ? ctxFor(archiveTab) : undefined}
        filters={filters}
        onApply={(f, showArchived) => {
          setFiltersOpen(false);
          const target =
            showArchived && archiveTab ? archiveTab.id : tab.archive ? undefined : search.tab;
          setSearch({ ...emptyFilters(), ...f, tab: target }, false);
        }}
      />
      <AssignOwnerDrawer
        c={forbidden ? null : assignCase}
        assignees={queue?.assignees ?? []}
        busy={action.isPending}
        error={assignError}
        onAssign={onAssign}
        onClose={() => {
          setAssignCase(null);
          setAssignError(null);
        }}
      />
    </AppPage>
  );
}

function emptyFilters(): QueueFilters {
  return Object.fromEntries(FILTER_KEYS.map((k) => [k, undefined]));
}

/** /internal/dashboard for someone with no dashboard role (an administrator with none goes on to
 * Admin settings). */
function NoQueuePage() {
  const { access } = route.useRouteContext();
  return (
    <AppPage>
      <InternalTopNav />
      <main className="flex-1">
        <QueueHero
          name={access.name}
          // Their own role, not a stand-in: the first one this app knows, or no tag.
          role={staffRolesIn(access.roles)[0]}
          queueRoles={[]}
          onRoleChange={() => {}}
          hero={null}
          showBanner={false}
          onApply={() => {}}
        />
        <PageGutter className="mt-8">
          <EmptyState title={QUEUE.noQueueTitle}>{QUEUE.noQueueBody}</EmptyState>
        </PageGutter>
      </main>
    </AppPage>
  );
}
