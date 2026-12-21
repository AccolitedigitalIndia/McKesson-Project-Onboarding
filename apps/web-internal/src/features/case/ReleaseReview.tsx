import {
  RELEASE_CHECK_LABELS,
  type CaseDetailResponse,
  type ReleaseCheck,
  type ReleaseConfigItem,
  type ReleaseField,
  type ReleaseIssue,
} from "@mckesson/api-types";
import {
  FieldError,
  Alert,
  Button,
  CheckIcon,
  DataTable,
  DetailList,
  DetailRow,
  Drawer,
  Panel,
  PanelHeading,
  PanelText,
  Pill,
  RadioList,
  TextArea,
  TextLink,
  WarningIcon,
  type DataTableColumn,
  type PillTone,
} from "@mckesson/ui";
import { useState, type ReactNode } from "react";
import { RELEASE } from "../../content/caseCopy";
import { useReleaseCase, useReleaseReviewAction } from "../../lib/caseApi";
import type { ExtraActionItem } from "./CaseOverview";
import type { QueueApiError } from "../../lib/queueApi";
import { Body, Footer, SaveError, type SaveFailure } from "./TaskDrawers";

// Sales' "Review & release" (Case Details prototype, `releaseReview`), on a case that waits for
// its release: the opportunity beside what the lookups found, the differences to look at, the
// onboarding configuration, and Start Onboarding. The release itself is the workflow's (the
// review task's "Release" answer, the dashboard's Start Onboarding); a difference is highlighted
// and never stops it (WF v2.1). Settling a difference and changing the configuration are the
// prototype's, kept by the mock.

const NOTE_MAX = 1000;

const CHECK_TONE: Record<ReleaseCheck, PillTone> = {
  match: "teal",
  differs: "amber",
  resolved: "teal",
  overridden: "teal",
};

function failure(error: QueueApiError | null): SaveFailure | null {
  if (!error) return null;
  const known =
    error.detail && Object.hasOwn(RELEASE.errors, error.detail)
      ? RELEASE.errors[error.detail]
      : undefined;
  return { message: known ?? RELEASE.fallbackError, reference: error.reference };
}

/** Start Onboarding from the case page: a button for wherever it is offered, the drawer that
 * confirms it, and whether it has just been done. */
export function useStartOnboarding(caseId: string, detail: CaseDetailResponse | undefined) {
  const release = useReleaseCase(caseId);
  const [open, setOpen] = useState(false);
  const [started, setStarted] = useState(false);
  const c = detail?.case;
  const can = !!c?.actions.includes("release");
  const review = detail?.releaseReview;
  const busy = release.isPending;
  const close = () => {
    if (busy) return;
    setOpen(false);
    release.reset();
  };
  const button = can ? (
    <Button disabled={busy} onClick={() => setOpen(true)}>
      {RELEASE.start}
    </Button>
  ) : null;
  const drawer = c && (
    <Drawer
      size="wide"
      open={open}
      onClose={close}
      title={RELEASE.startTitle}
      description={`${c.practice} · ${c.caseNumber}`}
      footer={
        <Footer
          busy={busy}
          save={RELEASE.start}
          onSave={() =>
            release.mutate(undefined, {
              onSuccess: () => {
                setStarted(true);
                setOpen(false);
              },
            })
          }
          onClose={close}
        />
      }
    >
      <Body>
        <SaveError error={failure(release.error)} />
        <p className="text-(--panel-title-fg) m-0 text-sm leading-[21px]">
          {RELEASE.startBody(c.practice, review?.contact)}
        </p>
        {review && review.openIssues > 0 && (
          <Alert type="warning">{RELEASE.startOpen(review.openIssues)}</Alert>
        )}
        {review && review.config.length > 0 && (
          <div className="flex flex-col gap-2">
            <PanelHeading size="sm">{RELEASE.configuration}</PanelHeading>
            <DetailList>
              {review.config.map((item) => (
                <DetailRow key={item.key} label={item.label}>
                  {item.value}
                </DetailRow>
              ))}
            </DetailList>
          </div>
        )}
      </Body>
    </Drawer>
  );
  return { button, drawer, started };
}

type Editing =
  | { kind: "resolve" | "override"; issue: ReleaseIssue }
  | { kind: "config"; item: ReleaseConfigItem }
  | null;

/** What settling a difference or changing a setting needs: the drawer, and what opens it. One
 * for the page, shared by the issues among the action items and the configuration below. */
export function useReleaseEditing(detail: CaseDetailResponse | undefined, caseId: string) {
  const action = useReleaseReviewAction(caseId);
  const [editing, setEditing] = useState<Editing>(null);
  const [choice, setChoice] = useState("");
  const [text, setText] = useState("");
  const [tried, setTried] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  const busy = action.isPending;
  const open = (next: NonNullable<Editing>) => {
    if (busy) return;
    action.reset();
    setSaved(null);
    setChoice(next.kind === "config" ? next.item.value : "");
    setText("");
    setTried(false);
    setEditing(next);
  };
  const close = () => {
    if (busy) return;
    setEditing(null);
    action.reset();
  };
  const done = (message: string) => {
    setSaved(message);
    setEditing(null);
  };

  const note = text.trim();
  const submit = () => {
    setTried(true);
    if (!editing) return;
    if (editing.kind === "config") {
      if (!choice || !note) return;
      action.mutate(
        { kind: "config", key: editing.item.key, body: { value: choice, reason: note } },
        { onSuccess: () => done(RELEASE.saved.config) },
      );
    } else if (editing.kind === "resolve") {
      if (choice !== "opportunity" && choice !== "external") return;
      action.mutate(
        {
          kind: "issue",
          issueId: editing.issue.id,
          body: { action: "resolve", use: choice, ...(note ? { note } : {}) },
        },
        { onSuccess: () => done(RELEASE.saved.resolved) },
      );
    } else {
      if (!note) return;
      action.mutate(
        { kind: "issue", issueId: editing.issue.id, body: { action: "override", note } },
        { onSuccess: () => done(RELEASE.saved.overridden) },
      );
    }
  };

  const resolving = editing?.kind === "resolve";
  const overriding = editing?.kind === "override";
  const title = !editing
    ? ""
    : editing.kind === "config"
      ? RELEASE.changeOf(editing.item.label)
      : resolving
        ? RELEASE.resolveOf(editing.issue.field)
        : RELEASE.overrideOf(editing.issue.field);

  const drawer = detail && (
    <Drawer
      size="wide"
      open={editing !== null}
      onClose={close}
      title={title}
      description={`${detail.case.practice} · ${detail.case.caseNumber}`}
      footer={
        <Footer
          busy={busy}
          save={resolving ? RELEASE.resolve : overriding ? RELEASE.override : RELEASE.save}
          onSave={submit}
          onClose={close}
        />
      }
    >
      {editing && (
        <Body>
          <SaveError error={failure(action.error)} />
          <PanelText>
            {editing.kind === "config"
              ? RELEASE.configDrawerBody
              : resolving
                ? editing.issue.text
                : RELEASE.overrideBody}
          </PanelText>
          {editing.kind !== "override" && (
            <div className="flex flex-col gap-2">
              <RadioList
                legend={editing.kind === "config" ? editing.item.label : RELEASE.useValue}
                name="release-choice"
                value={choice}
                divider={false}
                options={
                  editing.kind === "config"
                    ? editing.item.options.map((value) => ({ value, label: value }))
                    : [
                        {
                          value: "opportunity",
                          label: RELEASE.opportunityValue(editing.issue.opportunity),
                        },
                        {
                          value: "external",
                          label: RELEASE.externalValue(
                            editing.issue.source,
                            editing.issue.external,
                          ),
                        },
                      ]
                }
                onChange={setChoice}
              />
              <FieldError>{tried && !choice ? RELEASE.chooseValue : undefined}</FieldError>
            </div>
          )}
          <TextArea
            id="release-note"
            label={resolving ? RELEASE.note : RELEASE.reason}
            errorText={tried && !resolving && !note ? RELEASE.reasonRequired : undefined}
            value={text}
            maxLength={NOTE_MAX}
            onChange={(e) => setText(e.target.value)}
          />
        </Body>
      )}
    </Drawer>
  );
  return { open, busy, saved, drawer };
}

export type ReleaseEditing = ReturnType<typeof useReleaseEditing>;

/** Each difference the lookups found, as an action item: an open one with Resolve and Override
 * (for the rep who may settle it), a settled one with how it was settled. */
export function releaseIssueItems(
  detail: CaseDetailResponse,
  editing: ReleaseEditing,
): ExtraActionItem[] {
  const review = detail.releaseReview;
  if (!review) return [];
  return review.issues.map((issue) => ({
    id: `release-${issue.id}`,
    type: issue.settled ? "success" : "warning",
    title: issue.field,
    detail: issue.settled ? (
      <>
        {issue.text}{" "}
        <strong className="font-semibold">
          {RELEASE.settled(RELEASE_CHECK_LABELS[issue.settled], issue.note ?? "")}
        </strong>
      </>
    ) : (
      issue.text
    ),
    actions:
      !issue.settled && review.canEdit ? (
        <>
          <Button
            variant="tertiary"
            compact
            disabled={editing.busy}
            aria-label={RELEASE.resolveOf(issue.field)}
            onClick={() => editing.open({ kind: "resolve", issue })}
          >
            {RELEASE.resolve}
          </Button>
          <Button
            variant="secondary"
            compact
            disabled={editing.busy}
            aria-label={RELEASE.overrideOf(issue.field)}
            onClick={() => editing.open({ kind: "override", issue })}
          >
            {RELEASE.override}
          </Button>
        </>
      ) : undefined,
  }));
}

/** The Review & release section: the comparison, the configuration and Start Onboarding. The
 * differences themselves are among the page's action items. `start`: the Start Onboarding
 * button, when the viewer may. */
export function ReleaseReviewSection({
  detail,
  start,
  role,
  editing,
}: {
  detail: CaseDetailResponse;
  start: ReactNode;
  /** The role in the page's address, kept on the link to the Tasks page. */
  role?: string;
  editing: ReleaseEditing;
}) {
  const review = detail.releaseReview;
  if (!review) return null;
  const { busy, open } = editing;

  const columns: DataTableColumn<ReleaseField>[] = [
    { key: "field", header: RELEASE.field, width: "minmax(130px, 1fr)", cell: (f) => f.label },
    {
      key: "opportunity",
      header: RELEASE.opportunity,
      width: "minmax(150px, 1.3fr)",
      cell: (f) => f.opportunity,
    },
    {
      key: "external",
      header: RELEASE.external,
      width: "minmax(170px, 1.5fr)",
      cell: (f) => (
        <span className="flex flex-col">
          {f.external}
          <span className="text-(--panel-description-fg) text-xs leading-4">{f.source}</span>
        </span>
      ),
    },
    {
      key: "check",
      header: RELEASE.check,
      width: "130px",
      cell: (f) => (
        <Pill tone={CHECK_TONE[f.check]} icon={f.check === "differs" ? WarningIcon : CheckIcon}>
          {RELEASE_CHECK_LABELS[f.check]}
        </Pill>
      ),
    },
  ];

  // The settings as a table, like the comparison above: the setting, its value, then Change.
  const configColumns: DataTableColumn<ReleaseConfigItem>[] = [
    {
      key: "setting",
      header: RELEASE.setting,
      width: "minmax(160px, 1fr)",
      cell: (item) => item.label,
    },
    {
      key: "value",
      header: RELEASE.value,
      width: "minmax(200px, 2fr)",
      cell: (item) => <span className="font-semibold">{item.value}</span>,
    },
  ];

  return (
    <Panel title={RELEASE.title} description={RELEASE.body}>
      <DataTable
        label={RELEASE.tableLabel}
        columns={columns}
        rows={review.fields}
        rowKey={(f) => f.label}
      />

      <div className="flex flex-col gap-3">
        <PanelHeading>{RELEASE.configTitle}</PanelHeading>
        <PanelText>{RELEASE.configBody}</PanelText>
        <DataTable
          label={RELEASE.configTitle}
          columns={configColumns}
          rows={review.config}
          rowKey={(item) => item.key}
          rowActionWidth="88px"
          rowAction={
            review.canEdit
              ? (item) => (
                  <Button
                    variant="secondary"
                    compact
                    disabled={busy}
                    aria-label={RELEASE.changeOf(item.label)}
                    onClick={() => open({ kind: "config", item })}
                  >
                    {RELEASE.change}
                  </Button>
                )
              : undefined
          }
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <PanelText>
            {review.openIssues ? RELEASE.footOpen(review.openIssues) : RELEASE.footReady}
          </PanelText>
          {/* The review task's other answers (the engine's) are on the Tasks page. */}
          <TextLink
            to="/internal/cases/$caseId"
            params={{ caseId: detail.case.id }}
            search={{ role, tab: "tasks" }}
            chevron="right"
          >
            {RELEASE.otherAnswers}
          </TextLink>
        </div>
        {start}
      </div>
    </Panel>
  );
}
