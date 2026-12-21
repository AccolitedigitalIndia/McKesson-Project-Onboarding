import {
  CASE_HEALTH_LABELS,
  CUSTOMER_ACCESS_LABELS,
  HANDOFF_STATUS_LABELS,
  type AttentionKind,
  type CaseContact,
  type CaseDetailResponse,
  type CaseTone,
  type CustomerAccessState,
  type HandoffCard,
  type HandoffStatus,
} from "@mckesson/api-types";
import {
  Alert,
  Button,
  ButtonLink,
  CallIcon,
  Carousel,
  CheckIcon,
  CircleIcon,
  Drawer,
  GlanceTile,
  Initials,
  MailIcon,
  MilestoneColumn,
  Milestones,
  PageSection,
  PageSections,
  PanelCard,
  PanelHeading,
  Pill,
  ProgressCard,
  ScheduleIcon,
  SegmentedControl,
  StatusBadge,
  StatusDot,
  StepList,
  Tag,
  TextButton,
  TextLink,
  TileDivider,
  TileEntries,
  TileEntry,
  TileContact,
  TileContacts,
  TileFact,
  TileFooter,
  TilePerson,
  TileRecordLink,
  TileState,
  TileRow,
  TileRows,
  TileText,
  WarningIcon,
  type AlertType,
  type IconProps,
  type PillTone,
} from "@mckesson/ui";
import { useState, type ComponentType, type ReactNode } from "react";
import { CASE, OVERVIEW } from "../../content/caseCopy";
import { HealthBadge } from "../queue/columns";
import { dateTime, daysFromToday, isoDate } from "../queue/format";

// The Overview of a case (Figma "UI - case details", 197:32698): the action items for the viewer
// with a filter, the role's own work, the case at a glance (the customer's people, recent
// activity, dates, records) as a row of tiles, progress by function and the handoff milestones.
// The server decides what the role sees: a part it left out is not drawn.

const HANDOFF_PILL: Record<HandoffStatus, { tone: PillTone; icon: ComponentType<IconProps> }> = {
  not_started: { tone: "gray", icon: CircleIcon },
  in_progress: { tone: "blue", icon: ScheduleIcon },
  complete: { tone: "teal", icon: CheckIcon },
  blocked: { tone: "red", icon: WarningIcon },
  declined: { tone: "red", icon: WarningIcon },
};

const ACCESS_TONE: Record<CustomerAccessState, CaseTone> = {
  active: "teal",
  invited: "blue",
  not_invited: "gray",
  invitation_expired: "red",
  locked: "red",
  provisioning_failed: "red",
  signer_only: "gray",
};

type Filter = "all" | "critical" | "success" | "warning" | "paused";
const FILTERS: Filter[] = ["all", "critical", "success", "warning", "paused"];
/** How many action items show before "See more". */
const SHOWN = 3;

// An attention item's colour, as the alert it is drawn as and the filter it falls under. A blue
// item (the viewer's own next piece of work) is under "All" only.
const TONE_ALERT: Record<CaseTone, AlertType> = {
  red: "error",
  amber: "warning",
  teal: "success",
  gray: "paused",
  blue: "info",
};
const ALERT_FILTER: Partial<Record<AlertType, Filter>> = {
  error: "critical",
  warning: "warning",
  success: "success",
  paused: "paused",
};
// What has a task behind it: "Review" opens the Tasks page.
const REVIEWED_ON_TASKS: AttentionKind[] = ["issue", "overdue_issue", "customer_access"];

/** An action item the page adds to the server's (Sales: each difference to review). */
export interface ExtraActionItem {
  id: string;
  type: AlertType;
  title: string;
  detail?: ReactNode;
  /** Its buttons. */
  actions?: ReactNode;
}

interface ActionItem {
  id: string;
  type: AlertType;
  title: string;
  detail?: ReactNode;
  /** The viewer's next step. */
  next: boolean;
  kind?: AttentionKind;
  actions?: ReactNode;
}

/** What needs someone, for this role: the server's attention items, the viewer's next step when
 * none of them is it, and who the case waits on when it is not the viewer. */
function actionItems(detail: CaseDetailResponse, extra: ExtraActionItem[]): ActionItem[] {
  const items: ActionItem[] = detail.attention.map((a) => ({
    id: a.id,
    type: TONE_ALERT[a.tone],
    title: a.title,
    detail: a.detail,
    next: a.next,
    kind: a.kind,
  }));
  if (detail.nextStep && !items.some((i) => i.next))
    items.unshift({
      id: "next-step",
      type: "info",
      title: detail.nextStep.title,
      detail: detail.nextStep.text,
      next: true,
    });
  // The page's own items follow the viewer's next step.
  const after = items.findIndex((i) => i.next) + 1;
  items.splice(after, 0, ...extra.map((e) => ({ ...e, next: false })));
  const w = detail.waiting;
  const said = items.some((i) => i.kind === "waiting_on_customer" || i.kind === "waiting_on_team");
  if (!detail.nextStep && w.party !== "nobody" && !said) {
    const customer = w.party === "customer";
    items.push({
      id: "waiting",
      type: "paused",
      title: OVERVIEW.waitingOn(w.title),
      detail: [
        customer ? OVERVIEW.customerSide : OVERVIEW.mckessonSide,
        OVERVIEW.waitingDays(w.days),
        w.slaPaused ? CASE.slaPaused : null,
        w.reason,
      ]
        .filter(Boolean)
        .join(" · "),
      next: false,
    });
  }
  return items;
}

function ActionItems({
  detail,
  role,
  nextAction,
  extra,
}: {
  detail: CaseDetailResponse;
  role?: string;
  nextAction?: ReactNode;
  extra: ExtraActionItem[];
}) {
  const [chosen, setFilter] = useState<Filter>("all");
  const [all, setAll] = useState(false);
  const items = actionItems(detail, extra);
  // Only the filters an item falls under are offered, after "All"; with none (a plain "next
  // step" item, for instance, belongs to no category) the filters are not shown at all.
  const filters = FILTERS.filter(
    (f) => f === "all" || items.some((i) => ALERT_FILTER[i.type] === f),
  );
  const filterable = filters.length > 1;
  // A filter whose last item has gone falls back to "All".
  const filter = filters.includes(chosen) ? chosen : "all";
  const matching = items.filter((i) => filter === "all" || ALERT_FILTER[i.type] === filter);
  const shown = all ? matching : matching.slice(0, SHOWN);
  const next = detail.case.nextAction;

  const action = (item: ActionItem) => {
    if (item.actions) return item.actions;
    if (item.next && nextAction) return nextAction;
    if (item.kind && REVIEWED_ON_TASKS.includes(item.kind) && detail.openTasks != null)
      return (
        <ButtonLink
          to="/internal/cases/$caseId"
          params={{ caseId: detail.case.id }}
          search={{ role, tab: "tasks" }}
          variant="tertiary"
          compact
          aria-label={OVERVIEW.reviewOf(item.title)}
        >
          {OVERVIEW.review}
        </ButtonLink>
      );
    return undefined;
  };

  return (
    <PageSection title={OVERVIEW.actionsTitle} description={OVERVIEW.actionsBody}>
      {items.length === 0 ? (
        <Alert type="success" size="l" live={false} title={OVERVIEW.caughtUpTitle}>
          {OVERVIEW.caughtUpBody}
          {!next.mine && next.ownerLabel && ` ${OVERVIEW.caughtUpNext(next.ownerLabel)}`}
        </Alert>
      ) : (
        <>
          {filterable && (
            <SegmentedControl
              label={OVERVIEW.filterLabel}
              options={filters.map((value) => ({ value, label: OVERVIEW.filters[value] }))}
              value={filter}
              onChange={(value) => {
                setFilter(value);
                setAll(false);
              }}
              className="w-full"
            />
          )}
          <ul className="m-0 flex list-none flex-col gap-5 p-0">
            {shown.map((item) => (
              <li key={item.id} data-next={item.next || undefined}>
                <Alert
                  type={item.type}
                  size="l"
                  live={false}
                  title={item.next ? OVERVIEW.nextMark(item.title) : item.title}
                  actions={action(item)}
                  actionsAlign="end"
                >
                  {item.detail}
                </Alert>
              </li>
            ))}
          </ul>
          {matching.length > SHOWN && (
            <div className="flex justify-center">
              <TextButton aria-expanded={all} onClick={() => setAll((v) => !v)}>
                {all ? OVERVIEW.seeLess : OVERVIEW.seeMore}
              </TextButton>
            </div>
          )}
        </>
      )}
    </PageSection>
  );
}

const PROGRESS_TONE = { default: "on_track", amber: "at_risk", red: "overdue" } as const;

function FunctionProgress({ detail }: { detail: CaseDetailResponse }) {
  const lead = detail.role === "onboarding.team_lead";
  return (
    <PageSection
      title={OVERVIEW.progressTitle}
      description={lead ? OVERVIEW.progressBodyLead : OVERVIEW.progressBody}
    >
      <ul className="m-0 grid list-none grid-cols-1 gap-x-6 gap-y-5 p-0 sm:grid-cols-2 xl:grid-cols-3">
        {detail.functionProgress.map((p) => {
          const tone = PROGRESS_TONE[p.tone];
          return (
            <ProgressCard
              key={p.function}
              label={p.label}
              percent={p.percent}
              tone={tone}
              status={<StatusBadge tone={tone}>{CASE_HEALTH_LABELS[tone]}</StatusBadge>}
              statusLabel={CASE_HEALTH_LABELS[tone]}
              note={p.note}
            />
          );
        })}
      </ul>
    </PageSection>
  );
}

export function Handoff({ card }: { card: HandoffCard }) {
  const pill = HANDOFF_PILL[card.status];
  return (
    <PanelCard className="flex flex-col gap-3">
      <PanelHeading>{card.title}</PanelHeading>
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone={pill.tone} icon={pill.icon}>
          {HANDOFF_STATUS_LABELS[card.status]}
        </Pill>
        <span className="text-(--panel-description-fg) text-xs leading-4">
          {OVERVIEW.handoffCount(card.done, card.total)}
        </span>
      </div>
      <StepList steps={card.steps} labels={OVERVIEW.stepStates} className="mt-2" />
    </PanelCard>
  );
}

function HandoffReadiness({ detail }: { detail: CaseDetailResponse }) {
  if (!detail.handoff.length) return null;
  const own = detail.handoff.length === 1;
  return (
    <PageSection
      title={OVERVIEW.handoffTitle}
      description={own ? OVERVIEW.handoffBodyOwn : OVERVIEW.handoffBody}
    >
      <Milestones>
        {detail.handoff.map((card) => (
          <MilestoneColumn
            key={card.function}
            title={card.title}
            count={OVERVIEW.handoffOf(card.done, card.total)}
            status={
              <Pill tone={HANDOFF_PILL[card.status].tone}>
                {HANDOFF_STATUS_LABELS[card.status]}
              </Pill>
            }
          >
            <StepList connected steps={card.steps} labels={OVERVIEW.stepStates} />
          </MilestoneColumn>
        ))}
      </Milestones>
    </PageSection>
  );
}

function Contact({ person, team }: { person: CaseContact; team: boolean }) {
  return (
    <li className="flex items-start gap-3 py-4">
      <Initials name={person.name} size="sm" />
      <div className="min-w-0 flex-1">
        <p className="text-(--panel-title-fg) m-0 flex flex-wrap items-center gap-2 text-sm font-semibold leading-5">
          {person.name}
          {team && person.primary && <Tag size="sm">{OVERVIEW.primary}</Tag>}
        </p>
        {person.title && (
          <p className="text-(--panel-description-fg) m-0 text-[13px] leading-[18px]">
            {person.title}
          </p>
        )}
        <p className="text-(--color-content-muted) m-0 mt-2 flex items-start gap-1.5 text-xs leading-4">
          <StatusDot tone={ACCESS_TONE[person.access]} className="mt-1" />
          <span>
            <span className="font-semibold">{CUSTOMER_ACCESS_LABELS[person.access]}</span>
            {person.accessDetail && ` · ${person.accessDetail}`}
          </span>
        </p>
        {person.lastActivity && (
          <p className="text-(--panel-description-fg) m-0 mt-1 text-xs leading-4">
            {person.lastActivity}
          </p>
        )}
      </div>
    </li>
  );
}

/** Everyone the customer has on the case, with their access: opened from the customer tile and
 * from the rail's "View all contacts". */
export function ContactsDrawer({
  detail,
  open,
  onClose,
}: {
  detail: CaseDetailResponse;
  open: boolean;
  onClose: () => void;
}) {
  const people = detail.contacts ?? [];
  return (
    <Drawer
      size="wide"
      open={open}
      onClose={onClose}
      title={OVERVIEW.contactsDrawer}
      description={OVERVIEW.teamBody(detail.case.practice)}
      footer={
        <Button variant="secondary" className="flex-1" onClick={onClose}>
          {OVERVIEW.close}
        </Button>
      }
    >
      <ul className="divide-(--panel-line) m-0 list-none divide-y p-0 [&>*:first-child]:pt-0">
        {people.map((p) => (
          <Contact key={p.id} person={p} team={people.length > 1} />
        ))}
      </ul>
    </Drawer>
  );
}

/** "last signed in 2 days ago" as its own line: "Last signed in 2 days ago". */
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The customer's people: the primary contact and how to reach them; everyone in a drawer. */
function CustomerTile({ detail }: { detail: CaseDetailResponse }) {
  const [open, setOpen] = useState(false);
  const people = detail.contacts;
  if (!people) return null; // this role does not see the customer's people
  const team = people.length > 1;
  const person = people.find((p) => p.primary) ?? people[0];
  return (
    <GlanceTile
      fit
      title={team ? OVERVIEW.teamTitle : OVERVIEW.contactTitle}
      footer={
        team && (
          <TileFooter>
            <TextButton chevron="right" aria-haspopup="dialog" onClick={() => setOpen(true)}>
              {OVERVIEW.viewContacts}
            </TextButton>
          </TileFooter>
        )
      }
    >
      {person ? (
        <div className="flex flex-col gap-4">
          <TilePerson name={person.name} title={person.title} />
          <TileDivider className="mt-1" />
          <TileState
            label={CUSTOMER_ACCESS_LABELS[person.access]}
            detail={person.accessDetail && sentence(person.accessDetail)}
          />
          {(person.phone || person.email) && (
            <>
              <TileDivider />
              <TileContacts>
                {person.phone && (
                  <TileContact
                    href={`tel:${person.phone}`}
                    icon={<CallIcon size={16} />}
                    label={OVERVIEW.callTo(person.name)}
                  >
                    {person.phone}
                  </TileContact>
                )}
                {person.email && (
                  <TileContact
                    href={`mailto:${person.email}`}
                    icon={<MailIcon size={16} />}
                    label={OVERVIEW.emailTo(person.name)}
                  >
                    {person.email}
                  </TileContact>
                )}
              </TileContacts>
            </>
          )}
        </div>
      ) : (
        <TileText>{OVERVIEW.noContacts}</TileText>
      )}
      <ContactsDrawer detail={detail} open={open} onClose={() => setOpen(false)} />
    </GlanceTile>
  );
}

function ActivityTile({ detail, role }: { detail: CaseDetailResponse; role?: string }) {
  const entries = detail.recentActivity.slice(0, 2);
  return (
    <GlanceTile
      title={OVERVIEW.activityTitle}
      footer={
        <TextLink
          to="/internal/cases/$caseId"
          params={{ caseId: detail.case.id }}
          search={{ role, tab: "activity" }}
          chevron="right"
        >
          {OVERVIEW.viewAllActivity}
        </TextLink>
      }
    >
      {entries.length ? (
        <TileEntries>
          {entries.map((a) => (
            <TileEntry key={a.id} who={a.actor} when={dateTime(a.at)}>
              {a.text}
            </TileEntry>
          ))}
        </TileEntries>
      ) : (
        <TileText>{OVERVIEW.noActivity}</TileText>
      )}
    </GlanceTile>
  );
}

function DatesTile({ detail }: { detail: CaseDetailResponse }) {
  const c = detail.case;
  const d = detail.dates;
  const closed =
    c.outcome ??
    (c.status === "complete" ? "completed" : c.status === "declined" ? "declined" : null);
  // A case has no go-live date until one is set (the case system may not know it yet).
  const left = c.goLiveDate ? daysFromToday(c.goLiveDate) : null;
  const late = !closed && left !== null && left < 0;
  const countdown =
    closed === "completed"
      ? OVERVIEW.completed
      : closed
        ? OVERVIEW.closed
        : left === null
          ? undefined
          : OVERVIEW.goLiveIn(left);
  return (
    <GlanceTile
      title={OVERVIEW.datesTitle}
      aside={closed ? <Pill tone="gray">{d.slaNote}</Pill> : <HealthBadge c={c} />}
    >
      <div className="flex flex-col gap-4">
        {!closed && <TileText>{d.slaNote}</TileText>}
        <dl className="m-0 grid grid-cols-2 gap-x-4">
          <TileFact
            label={OVERVIEW.targetGoLive}
            note={
              <span className={late ? "text-(--tone-overdue-fg)" : undefined}>{countdown}</span>
            }
          >
            <span className={late ? "text-(--tone-overdue-fg)" : undefined}>
              {c.goLiveDate ? isoDate(c.goLiveDate) : OVERVIEW.none}
            </span>
          </TileFact>
          <TileFact label={OVERVIEW.timeWithTeam}>{OVERVIEW.daysCount(d.daysWithTeam)}</TileFact>
        </dl>
        <TileDivider />
        <dl className="m-0 grid grid-cols-2 gap-x-4">
          <TileFact label={OVERVIEW.created}>{isoDate(d.createdOn)}</TileFact>
          <TileFact label={OVERVIEW.lastUpdate} note={d.lastUpdatedBy}>
            {d.lastUpdatedAt ? isoDate(d.lastUpdatedAt) : OVERVIEW.none}
          </TileFact>
        </dl>
      </div>
    </GlanceTile>
  );
}

function RecordsTile({ detail }: { detail: CaseDetailResponse }) {
  if (!detail.records.length) return null;
  return (
    <GlanceTile title={OVERVIEW.recordsTitle}>
      <TileRows>
        {detail.records.map((r) => (
          <TileRow key={r.label} label={r.label} muted={!r.value}>
            {!r.value ? (
              OVERVIEW.notCreated
            ) : r.url ? (
              <TileRecordLink href={r.url}>{r.value}</TileRecordLink>
            ) : (
              r.value
            )}
          </TileRow>
        ))}
      </TileRows>
    </GlanceTile>
  );
}

/** The case at a glance: the customer's people (for the roles that see them), recent activity,
 * dates and the system-of-record links, as tiles in a row. */
function AtAGlance({ detail, role }: { detail: CaseDetailResponse; role?: string }) {
  return (
    <PageSection title={OVERVIEW.glanceTitle}>
      <Carousel
        label={OVERVIEW.glanceTitle}
        labels={{ previous: OVERVIEW.glancePrevious, next: OVERVIEW.glanceNext }}
      >
        <CustomerTile detail={detail} />
        <ActivityTile detail={detail} role={role} />
        <DatesTile detail={detail} />
        <RecordsTile detail={detail} />
      </Carousel>
    </PageSection>
  );
}

/** `role`: the role in the page's address, kept on the links to the page's other sections. */
export function CaseOverview({
  detail,
  role,
  work,
  nextAction,
  actionItems: extra = [],
}: {
  detail: CaseDetailResponse;
  role?: string;
  /** Action items the page adds after the viewer's next step (Sales: the differences). */
  actionItems?: ExtraActionItem[];
  /** The button that takes the viewer's next step (Sales: Start Onboarding). */
  nextAction?: ReactNode;
  /** The role's own work, after the action items: Sales' Review & release. */
  work?: ReactNode;
}) {
  return (
    <PageSections>
      <ActionItems detail={detail} role={role} nextAction={nextAction} extra={extra} />
      {work}
      <AtAGlance detail={detail} role={role} />
      <FunctionProgress detail={detail} />
      <HandoffReadiness detail={detail} />
    </PageSections>
  );
}
