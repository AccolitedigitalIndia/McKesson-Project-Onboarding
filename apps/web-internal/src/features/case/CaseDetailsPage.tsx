import {
  CASE_OUTCOME_LABELS,
  CASE_STATUS_LABELS,
  type CaseDetailResponse,
  type CaseStatus,
  type StaffAccess,
} from "@mckesson/api-types";
import {
  Alert,
  AppPage,
  Button,
  CheckIcon,
  DetailLayout,
  EmptyState,
  ErrorIcon,
  HomeStorageGlyph,
  ListAltGlyph,
  PauseIcon,
  Pill,
  ScheduleIcon,
  SideNav,
  SideNavAccordion,
  SideNavLink,
  SideNavPerson,
  SideNavSection,
  SideNavTitle,
  Skeleton,
  Tag,
  TextButton,
  TextLink,
  WarningIcon,
  type IconProps,
  type PillTone,
} from "@mckesson/ui";
import { getRouteApi, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ComponentType, type ReactNode } from "react";
import { InternalTopNav } from "../../components/InternalTopNav";
import { CASE, RELEASE } from "../../content/caseCopy";
import { useCaseDetail } from "../../lib/caseApi";
import { PriorityValue } from "../queue/columns";
import { clockTime } from "../queue/format";
import { queueRolesOf, roleFromSlug, roleSlug } from "../queue/landing";
import { lastQueue, noteCaseOpened } from "../queue/returnTo";
import { isQueueRole, type QueueRole } from "../queue/roles";
import { CaseOverview, ContactsDrawer } from "./CaseOverview";
import { CaseTasks } from "./CaseTasks";
import { caseNav, currentItem } from "./nav";
import type { CaseTab } from "./search";
import {
  releaseIssueItems,
  ReleaseReviewSection,
  useReleaseEditing,
  useStartOnboarding,
} from "./ReleaseReview";
import { PageFeedback } from "./PageFeedback";

// Case Details (Figma "McKesson Wireframes" V1 Left Rail, 1623:2526): the case's header and its
// sections in a left rail, the open section beside it. The case is opened in one of the
// person's roles: the one the address names, else the dashboard they came from, else the first
// of their roles that may see the case (the server decides, and the address is then updated).

const route = getRouteApi("/internal/cases/$caseId");

// The 16px icon of each section's link in the rail (the functions have a status line instead).
const TAB_ICON: Partial<Record<CaseTab, ComponentType<IconProps>>> = {
  overview: HomeStorageGlyph,
  tasks: ListAltGlyph,
};

const STATUS_PILL: Record<CaseStatus, { tone: PillTone; icon: ComponentType<IconProps> }> = {
  ready_for_review: { tone: "blue", icon: ScheduleIcon },
  in_progress: { tone: "blue", icon: ScheduleIcon },
  waiting_on_customer: { tone: "gray", icon: PauseIcon },
  with_credit: { tone: "blue", icon: ScheduleIcon },
  credit_info_requested: { tone: "amber", icon: WarningIcon },
  with_gpo: { tone: "blue", icon: ScheduleIcon },
  with_mdm: { tone: "blue", icon: ScheduleIcon },
  returned: { tone: "amber", icon: WarningIcon },
  complete: { tone: "teal", icon: CheckIcon },
  declined: { tone: "red", icon: ErrorIcon },
};

const CANCELLED_PILL = { tone: "gray", icon: ErrorIcon } as const;

/** The way back to the dashboard the case was opened from, as it was left. Always reads "My Queue". */
function BackLink({ role }: { role: QueueRole | null }) {
  const place = lastQueue();
  if (!role) {
    return (
      <TextLink to="/internal/dashboard" chevron="left">
        {CASE.myQueue}
      </TextLink>
    );
  }
  const from = place && place.role === role ? place.search : {};
  return (
    <TextLink
      to="/internal/dashboard/$role"
      params={{ role: roleSlug(role) }}
      search={from}
      chevron="left"
    >
      {CASE.myQueue}
    </TextLink>
  );
}

/** Practice name, case number, status, priority and what else stands out (the case header). */
function CaseHeader({ detail, role }: { detail: CaseDetailResponse; role: QueueRole | null }) {
  const c = detail.case;
  // A closed case shows how it ended: a cancelled case keeps the status it was cancelled in.
  const cancelled = c.outcome === "cancelled";
  const status = cancelled ? CANCELLED_PILL : STATUS_PILL[c.status];
  return (
    <div className="flex flex-col gap-10">
      <BackLink role={role} />
      <div className="flex flex-col gap-4">
        <SideNavTitle title={c.practice} eyebrow={CASE.caseNumber(c.caseNumber)} />
        <div className="flex flex-col items-start gap-3">
          <Pill tone={status.tone} icon={status.icon}>
            {cancelled ? CASE_OUTCOME_LABELS.cancelled : CASE_STATUS_LABELS[c.status]}
          </Pill>
          <div className="flex flex-wrap items-center gap-3">
            <PriorityValue c={c} />
            {c.stalled && (
              <Pill tone="amber" icon={PauseIcon}>
                {CASE.stalled}
              </Pill>
            )}
            {detail.readOnly && <Tag>{CASE.readOnly}</Tag>}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Who the case belongs to and who to reach: its owner, its sales rep and (for the roles that
 * see the customer's people) the primary contact, with the way to everyone the customer has. */
function CasePeople({ detail }: { detail: CaseDetailResponse }) {
  const [open, setOpen] = useState(false);
  const c = detail.case;
  const contacts = detail.contacts ?? [];
  const primary = contacts.find((p) => p.primary) ?? contacts[0];
  return (
    <>
      <SideNavAccordion
        title={CASE.people}
        footer={
          primary && (
            <TextButton chevron="right" aria-haspopup="dialog" onClick={() => setOpen(true)}>
              {CASE.viewContacts}
            </TextButton>
          )
        }
      >
        <SideNavPerson
          label={CASE.owner}
          name={c.owner ? c.owner.name : CASE.noOwner}
          vacant={!c.owner}
          strong={!!c.owner}
          after={c.ownerIsMe && <Tag>{CASE.you}</Tag>}
        />
        {c.salesRep && <SideNavPerson label={CASE.salesRep} name={c.salesRep} />}
        {primary && <SideNavPerson label={CASE.primaryContact} name={primary.name} />}
      </SideNavAccordion>
      <ContactsDrawer detail={detail} open={open} onClose={() => setOpen(false)} />
    </>
  );
}

/** The rail before there is a case to show: the way back, and placeholders while it loads. */
function EmptyRail({ role, loading }: { role: QueueRole | null; loading: boolean }) {
  return (
    <SideNav label={CASE.navLabel} header={<BackLink role={role} />}>
      {loading && (
        <div className="flex flex-col gap-3">
          {[0, 1, 2, 3, 4].map((n) => (
            <Skeleton key={n} className="h-8" />
          ))}
        </div>
      )}
    </SideNav>
  );
}

function Shell({ role, children }: { role: QueueRole | null; children: ReactNode }) {
  return (
    <AppPage fill>
      <InternalTopNav role={role ?? undefined} plain />
      {children}
    </AppPage>
  );
}

/** The page of one case, in one role. Keyed by both, so opening another case, or the same case
 * in another of the person's roles, starts clean: no saved message, open drawer or half-written
 * review of the one before is carried over. (A tab change keeps the page.) */
export function CaseDetailsPage() {
  const { caseId } = route.useParams();
  const { role } = route.useSearch();
  return <CasePage key={`${caseId}:${role ?? ""}`} caseId={caseId} />;
}

function CasePage({ caseId }: { caseId: string }) {
  const { access }: { access: StaffAccess } = route.useRouteContext();
  const search = route.useSearch();
  const navigate = useNavigate();

  const held = queueRolesOf(access);
  // The role named in the address (the route has checked the person holds it; the dashboard's
  // links name theirs). With none, the server opens the case in the first of the person's roles
  // that may see it.
  const asked = search.role ? roleFromSlug(search.role, held) : null;

  const query = useCaseDetail(caseId, asked);
  const detail = query.data;
  // Sales "Start onboarding", offered on the next step and under Review & release.
  const start = useStartOnboarding(caseId, detail);
  // Sales' review before the release: the issues are action items, the settings a table.
  const review = useReleaseEditing(detail, caseId);
  const shown = detail && isQueueRole(detail.role) ? detail.role : null;
  const role = shown ?? asked;

  // The content beside the rail scrolls on its own from `lg`; below it, the window does.
  const content = useRef<HTMLDivElement>(null);
  useEffect(() => {
    noteCaseOpened(); // coming back to the dashboard from here restores its place
    window.scrollTo(0, 0);
    content.current?.scrollTo?.(0, 0);
  }, [caseId]);

  // Name the role in the address once the server has said which one the case opened in, so the
  // link can be shared and a reload opens the same view.
  const slug = shown ? roleSlug(shown) : null;
  useEffect(() => {
    if (!slug || search.role === slug) return;
    void navigate({
      to: "/internal/cases/$caseId",
      params: { caseId },
      search: { ...search, role: slug },
      replace: true,
    });
  }, [slug, search, caseId, navigate]);

  // The role is not the person's any more (403): the access-denied screen, as everywhere.
  const forbidden = query.error?.status === 403;
  useEffect(() => {
    if (forbidden) void navigate({ to: "/access-denied" });
  }, [forbidden, navigate]);

  // Gone (404) or refused (403) on a refresh: the person may no longer see the case (it left
  // their role's queue, or their access changed), so what was loaded before is taken down at
  // once, before the access-denied screen arrives.
  const gone = query.error?.status === 404;
  if (!detail || gone || forbidden) {
    const error = query.error;
    const loading = !error || forbidden;
    return (
      <Shell role={role}>
        <DetailLayout nav={<EmptyRail role={role} loading={loading} />}>
          <main className="px-6 py-8 lg:px-8">
            {loading ? (
              <div role="status" aria-label={CASE.loading} className="flex flex-col gap-6">
                <Skeleton className="h-24" />
                <Skeleton className="h-64" />
                <Skeleton className="h-48" />
              </div>
            ) : error.status === 404 ? (
              <EmptyState title={CASE.notFoundTitle}>{CASE.notFoundBody}</EmptyState>
            ) : (
              <div className="flex flex-col items-start gap-4">
                <Alert type="error" title={CASE.loadFailed}>
                  {CASE.loadFailedBody}
                  {error.reference && ` ${CASE.reference(error.reference)}`}
                </Alert>
                <Button variant="secondary" onClick={() => void query.refetch()}>
                  {CASE.retry}
                </Button>
              </div>
            )}
          </main>
        </DetailLayout>
      </Shell>
    );
  }

  const groups = caseNav(detail);
  // A function role's Overview is its own work: its function's page, then the case's progress.
  const current = currentItem(groups, search.tab);
  const synced = detail.source.lastSyncedAt;

  return (
    <Shell role={role}>
      <DetailLayout
        contentRef={content}
        nav={
          <SideNav label={CASE.navLabel} header={<CaseHeader detail={detail} role={role} />}>
            <CasePeople detail={detail} />
            {groups.map((group) => {
              const links = group.items.map((item) => (
                <SideNavLink
                  key={item.tab}
                  to="/internal/cases/$caseId"
                  params={{ caseId }}
                  search={{
                    role: search.role,
                    tab: item.tab === "overview" ? undefined : item.tab,
                  }}
                  active={item.tab === current.tab}
                  icon={TAB_ICON[item.tab]}
                  count={item.count}
                  urgent={item.urgent}
                >
                  {item.label}
                </SideNavLink>
              ));
              return (
                <SideNavSection key={group.label} label={group.label}>
                  {links}
                </SideNavSection>
              );
            })}
          </SideNav>
        }
      >
        <main className="flex flex-col gap-6 px-6 py-8 lg:px-8">
          {query.error && (
            <Alert type="warning">
              {CASE.refreshFailed}
              {query.error.reference && ` ${CASE.reference(query.error.reference)}`}
            </Alert>
          )}
          {detail.source.stale && (
            <Alert type="warning" title={CASE.staleTitle}>
              {CASE.staleBody(synced ? clockTime(synced) : "")}
            </Alert>
          )}
          <PageFeedback saved={(start.started && RELEASE.started) || review.saved || null} />
          {detail.notices.map((notice, n) => (
            // The server sends them in order and two may share a title.
            <Alert key={`${n}-${notice.title}`} type={notice.tone} title={notice.title}>
              {notice.body}
            </Alert>
          ))}
          {current.tab === "overview" ? (
            <CaseOverview
              detail={detail}
              role={search.role}
              nextAction={start.button}
              actionItems={releaseIssueItems(detail, review)}
              work={
                detail.releaseReview ? (
                  <ReleaseReviewSection
                    detail={detail}
                    start={start.button}
                    role={search.role}
                    editing={review}
                  />
                ) : null
              }
            />
          ) : (
            <CaseTasks detail={detail} />
          )}
          {start.drawer}
          {review.drawer}
        </main>
      </DetailLayout>
    </Shell>
  );
}
