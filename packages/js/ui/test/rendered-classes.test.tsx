// Author: Mehzabeen Malik
//
// Renders every component in each of its states and checks that every class
// in the output is a real Tailwind utility once the design tokens are loaded,
// like classes.test.ts does for the Button and Link class helpers.

import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "@tailwindcss/node";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  Alert,
  ButtonAnchor,
  CodeInput,
  Divider,
  Heading,
  Intro,
  LegalEmbed,
  LegalPage,
  LegalSection,
  LegalText,
  Modal,
  PasswordField,
  ProgressRing,
  RadioCard,
  RadioCardGroup,
  RequirementList,
  StatusPage,
  StatusMessage,
  StepLabel,
  TextAnchor,
  TextButton,
  TextField,
  UnauthFooter,
  UnauthLayout,
  WorkspaceLoading,
  DataTable,
  Drawer,
  EmptyState,
  FilterChip,
  HeroBanner,
  HeroBarRow,
  HeroCard,
  HeroCountRow,
  HeroStatusRow,
  HeroMetric,
  HeroPanel,
  IconButton,
  ListIcon,
  Pill,
  ProgressBar,
  RadioList,
  SearchField,
  SegmentedControl,
  Skeleton,
  Tabs,
  Tag,
  Toggletip,
  WarningIcon,
  ArrowForwardIcon,
  AccordionSection,
  CheckboxGroup,
  CountTag,
  NumberBadge,
  FilterGlyph,
  NotificationCard,
  NotificationsPanel,
  Pagination,
  PriorityBadge,
  StatusBadge,
  AppHeader,
  Button,
  IconButtonAnchor,
  RowLinkAnchor,
  ProgressStat,
  RingStat,
  SummaryBand,
  SummaryCard,
  SummaryColumn,
  SummaryColumns,
  SummaryField,
  SummaryPanel,
  SummaryText,
  ToneText,
  AppPage,
  CellText,
  HeroCardSkeleton,
  HeroText,
  HeroTitle,
  PageGutter,
  RecordCard,
  RecordCardGrid,
  TabDescription,
  DetailLayout,
  DetailList,
  DetailRow,
  Initials,
  Panel,
  PanelCard,
  SideNav,
  SideNavAnchor,
  HomeStorageGlyph,
  SideNavAccordion,
  SideNavPerson,
  SideNavSection,
  SideNavTitle,
  StatusDot,
  StepList,
  Carousel,
  FieldError,
  GlanceTile,
  MilestoneColumn,
  Milestones,
  PageSection,
  PageSections,
  PanelHeading,
  PanelText,
  ProgressCard,
  ProgressCircle,
  TileDivider,
  TileEntries,
  TileEntry,
  TileFact,
  TileContact,
  TileContacts,
  TileFooter,
  TilePerson,
  TileRecordLink,
  TileState,
  TileRow,
  TileRows,
  TileText,
  TextArea,
  SimpleDropdown,
  PanelText,
} from "../src";

const here = dirname(fileURLToPath(import.meta.url));

// Marker classes that other utilities refer to and that emit no CSS themselves.
const MARKERS = new Set(["peer", "group", "group/field"]);

function Gallery() {
  return (
    <UnauthLayout
      logo={{ src: "/logo.svg", alt: "McKesson" }}
      photoSrc="/photo.jpg"
      glowSrc="/glow.svg"
      eyebrow="McKESSON ONBOARD"
      cardFooter={
        <LegalText>
          Agree to the{" "}
          <TextAnchor variant="inline" href="https://example.com/terms">
            Terms
          </TextAnchor>
        </LegalText>
      }
      footer={
        <>
          <UnauthFooter
            copyright="©2026"
            links={[{ href: "https://example.com", label: "Contact" }]}
          />
          <UnauthFooter copyright="©2026" links={[{ href: undefined, label: "Not configured" }]} />
        </>
      }
    >
      <StepLabel>Step 1 of 3</StepLabel>
      <Heading>Title</Heading>
      <Intro>Intro</Intro>
      <TextField id="a" label="Email" />
      <TextField id="b" label="Email" errorText="Wrong" errorPlacement="overlay" />
      <TextField id="c" label="Email" invalid />
      <TextField id="e" label="First name" helperText="Please provide your first name" />
      <TextField id="f" label="First name" status="valid" defaultValue="Paul" />
      <TextField id="g" label="First name" status="success" defaultValue="Paul" />
      <TextField id="h" label="First name" disabled helperText="Locked" />
      <PasswordField id="d" label="Password" showLabel="Show" hideLabel="Hide" />
      <CodeInput value="12" onChange={() => {}} label="Code" digitLabel={(n) => `Digit ${n}`} />
      <CodeInput
        value=""
        onChange={() => {}}
        label="Code"
        digitLabel={(n) => `Digit ${n}`}
        invalid
      />
      <Alert title="That code isn't right">Try again.</Alert>
      <Alert>Too many attempts.</Alert>
      <Alert type="info" title="Info">
        Text
      </Alert>
      <Alert type="warning" title="Warning">
        Text
      </Alert>
      <Alert type="success">Text</Alert>
      <CodeInput value="1" onChange={() => {}} label="Code" digitLabel={(n) => `D ${n}`} disabled />
      <RadioCardGroup name="m" legend="Method" value="a" onChange={() => {}}>
        <RadioCard value="a" title="Passkey" tag="Recommended" description="Use your face." />
        <RadioCard value="b" title="Password" description="Create one." />
        <RadioCard value="c" title="Other" disabled />
      </RadioCardGroup>
      <RadioCardGroup
        name="n"
        legend="Method"
        hideLegend
        value={null}
        onChange={() => {}}
        errorText="Choose one"
      >
        <RadioCard value="a" title="Passkey" />
      </RadioCardGroup>
      <StatusMessage>Sent.</StatusMessage>
      <Divider />
      <TextButton chevron="right">Resend</TextButton>
      <TextButton aria-disabled="true">Resend</TextButton>
      <ButtonAnchor href={undefined} unavailableHint="Not yet" fullWidth>
        Support
      </ButtonAnchor>
      <ProgressRing size={48} />
      <WorkspaceLoading title="Setting up" body="Reading your access" />
      <Modal open onClose={() => {}} title="Session" description="Why">
        Body
      </Modal>
      <Modal open onClose={() => {}} title="Form" align="start">
        Body
      </Modal>
      <RequirementList
        title="Password must include"
        metLabel="met"
        notMetLabel="not met"
        items={[
          { id: "a", label: "At least 10 characters", met: true },
          { id: "b", label: "One number", met: false },
        ]}
      />
      <StatusPage
        logo={{ src: "/logo.svg", alt: "McKesson" }}
        account={{ initials: "DT", name: "Dr. Patel", detail: "Patel Ophthalmology" }}
        notifications={{ label: "Notifications" }}
        accountMenu={[{ label: "Sign out", onSelect: () => {} }]}
        title="No access"
        description="Why"
      >
        <TextButton>Sign out</TextButton>
      </StatusPage>
      <LegalPage
        logo={{ src: "/logo.svg", alt: "McKesson" }}
        back={<TextAnchor href="/">Back</TextAnchor>}
        title="Terms of Use"
        lastUpdated={{ label: "Last updated:", date: "May 12, 2023" }}
        footer={<UnauthFooter copyright="©2026" links={[]} />}
      >
        <LegalEmbed src="https://forms.example.com" title="Form" />
        <LegalSection heading="1. Introduction">
          <p>
            Text with <a href="/x">a link</a> and <strong>bold</strong>.
          </p>
          <ul>
            <li>Item</li>
          </ul>
        </LegalSection>
      </LegalPage>
    </UnauthLayout>
  );
}

// Command Center: work-queue components in each of their states.
function QueueGallery() {
  const rows = [{ id: "a", name: "Whitfield" }];
  return (
    <div>
      <HeroPanel label="Summary">
        <Tag variant="onDark">Onboarding Specialist</Tag>
        <HeroCard title="My Queue" info="Why" footer="Assigned to me">
          <HeroMetric value={8} />
          <HeroMetric value="$1.2M" />
          <HeroStatusRow tone="overdue" label="Overdue" count={1} onSelect={() => {}} />
          <HeroStatusRow tone="at_risk" label="At Risk" count={2} />
          <HeroStatusRow tone="info" label="Unassigned" count={2} />
          <HeroStatusRow tone="on_track" label="On Track" count={6} />
          <HeroCountRow label="Unassigned" count={1} onSelect={() => {}} />
          <HeroCountRow label="Blocked" count={6} />
          <HeroBarRow
            label="Credit"
            percent={50}
            value="1 of 2"
            suffix="at risk"
            onSelect={() => {}}
          />
          <HeroBarRow label="GPO" percent={0} value="0 of 0" suffix="at risk" />
        </HeroCard>
        <HeroBanner
          strong="Credit is causing the most delays."
          text="2 of 3"
          action={{ label: "View", onClick: () => {} }}
        />
        <Skeleton tone="onDark" className="h-7" />
      </HeroPanel>
      {(["blue", "amber", "red", "teal", "gray"] as const).map((t) => (
        <Pill key={t} tone={t} icon={WarningIcon}>
          {t}
        </Pill>
      ))}
      <Tag size="sm">Reassigned</Tag>
      <ProgressBar value={40} label="Progress" />
      <ProgressBar value={40} label="Progress" tone="amber" />
      <ProgressBar value={40} label="Progress" tone="red" />
      <Tabs
        label="Views"
        idPrefix="t"
        panelId="p"
        value="a"
        onChange={() => {}}
        items={[
          { id: "a", label: "My Queue", count: 8 },
          { id: "b", label: "All" },
        ]}
      />
      <Toggletip text="Note" />
      <Toggletip text="Note" tone="onDark" />
      <IconButton icon={ArrowForwardIcon} label="Open" />
      <IconButton icon={ArrowForwardIcon} label="Open" shape="square" />
      <IconButton icon={ArrowForwardIcon} label="Open" shape="onDark" disabled />
      <IconButtonAnchor icon={ArrowForwardIcon} label="Open" href="/x" />
      <RowLinkAnchor href="/x">Whitfield Cardiology</RowLinkAnchor>
      <Button variant="secondary" icon={FilterGlyph}>
        Filter By
      </Button>
      <SearchField label="Search by customer" placeholder="Search" />
      <SegmentedControl
        label="View as"
        value="list"
        onChange={() => {}}
        options={[
          { value: "list", label: "List", icon: ListIcon },
          { value: "cards", label: "Cards" },
        ]}
      />
      <SegmentedControl
        label="View as"
        tone="onDark"
        value="a"
        onChange={() => {}}
        options={[
          { value: "a", label: "Specialist" },
          { value: "b", label: "Team Lead" },
        ]}
      />
      <FilterChip onRemove={() => {}}>Status: At Risk</FilterChip>
      <EmptyState title="Your queue is empty" action={<Button>Clear</Button>}>
        Cases appear here.
      </EmptyState>
      <Skeleton className="h-7" />
      <RadioList
        legend="Owner"
        name="owner"
        value=""
        onChange={() => {}}
        options={[
          { value: "", label: "All owners", count: 3 },
          { value: "x", label: "Avery Chen" },
        ]}
      />
      <DataTable
        label="Queue"
        rows={rows}
        rowKey={(r) => r.id}
        sort={{ key: "name", direction: "asc" }}
        onSort={() => {}}
        columns={[
          {
            key: "name",
            header: "Practice",
            width: "1fr",
            sortable: true,
            info: "Why",
            cell: (r) => r.name,
          },
          { key: "x", header: "Other", width: "100px", sortable: true, cell: () => "x" },
          { key: "y", header: "Plain", width: "100px", cell: () => "y" },
        ]}
        expansion={{
          isExpanded: () => true,
          onToggle: () => {},
          label: (r) => r.name,
          title: (r) => r.name,
          action: () => (
            <Button variant="secondary" compact>
              View Full Details
            </Button>
          ),
          render: () => (
            <SummaryPanel
              band={
                <SummaryBand>
                  <RingStat
                    label="Customer Response"
                    percent={72}
                    tone="on_track"
                    status="On Track"
                  />
                  <RingStat
                    label="Credit & Underwriting"
                    percent={12}
                    tone="at_risk"
                    status="At Risk"
                  />
                  <RingStat label="MDM & Identity" percent={90} tone="overdue" status="Overdue" />
                </SummaryBand>
              }
            >
              <SummaryCard>
                <SummaryColumns>
                  <SummaryColumn>
                    <SummaryField label="Overall Progress">
                      <ProgressStat value={50} label="Progress" tone="on_track" status="On Track" />
                    </SummaryField>
                    <SummaryField label="Estimated Value">$12,000,000</SummaryField>
                  </SummaryColumn>
                  <SummaryColumn>
                    <SummaryField label="Field/Specialty">Cardiology</SummaryField>
                    <SummaryField label="Go Live">May 2, 2026</SummaryField>
                  </SummaryColumn>
                </SummaryColumns>
              </SummaryCard>
              <SummaryCard size="sm">
                <SummaryField label="Blocker">
                  <SummaryText>
                    Awaiting credit decision <ToneText tone="at_risk">At Risk</ToneText>
                  </SummaryText>
                </SummaryField>
              </SummaryCard>
            </SummaryPanel>
          ),
        }}
        rowAction={() => <IconButton icon={ArrowForwardIcon} label="Open" />}
      />
      <AppPage fill>
        <PageGutter as="main">
          <HeroTitle>Welcome</HeroTitle>
          <HeroText tone="sub">You have 2 open cases.</HeroText>
          <HeroText tone="date">Monday</HeroText>
          <HeroCardSkeleton />
          <TabDescription>Cases assigned to you.</TabDescription>
          <CellText tone="muted">Not blocked</CellText>
          <CellText tone="danger" title="Past due">
            Dec 4, 2026
          </CellText>
          <CellText tone="strong">Dec 4, 2026</CellText>
          <CellText icon={ArrowForwardIcon} iconTone="warning">
            2 open
          </CellText>
          <CellText tone="muted" icon={ArrowForwardIcon} iconTone="success">
            No open issues
          </CellText>
          <RecordCardGrid label="Cases">
            <RecordCard
              title="Whitfield Cardiology"
              subtitle="Internal Medicine"
              action={<IconButton icon={ArrowForwardIcon} label="Open" />}
              fields={[
                { key: "a", label: "Priority", value: "$90K", roomy: true },
                { key: "b", label: "Go Live", value: "May 2, 2026" },
                { key: "c", label: "Next Action", value: "Follow up" },
              ]}
              footer={<Button>Start Onboarding</Button>}
            />
            <RecordCard as="div" title="Reeves Family Medicine" fields={[]} />
          </RecordCardGrid>
        </PageGutter>
      </AppPage>
      <Drawer open onClose={() => {}} title="Filters" description="8 cases" footer="Buttons">
        <AccordionSection title="Milestone" open count={1} onToggle={() => {}}>
          <CheckboxGroup
            legend="Milestone"
            allLabel="All"
            values={["a"]}
            onChange={() => {}}
            options={[
              { value: "a", label: "Not started" },
              { value: "b", label: "Submitted" },
            ]}
          />
        </AccordionSection>
        <AccordionSection title="Status" open={false} onToggle={() => {}}>
          x
        </AccordionSection>
      </Drawer>
      <Drawer open size="wide" onClose={() => {}} title="Action items" />
      <StatusBadge tone="on_track">On Track</StatusBadge>
      <StatusBadge tone="overdue" count={1} wide>
        Overdue
      </StatusBadge>
      <StatusBadge tone="needs_review">Needs Review</StatusBadge>
      <StatusBadge tone="validated">Validated</StatusBadge>
      <StatusBadge tone="captured">Captured</StatusBadge>
      <StatusBadge tone="externally_sourced">Externally Sourced</StatusBadge>
      <NumberBadge variant="blue">6</NumberBadge>
      <CountTag>8</CountTag>
      <CountTag urgent>1</CountTag>
      <PriorityBadge level="high" label="High priority">
        $12M
      </PriorityBadge>
      <Pagination page={2} pageCount={3} onPageChange={() => {}} summary="Showing 11-20 of 24" />
      <AppHeader
        divider
        tone="tinted"
        logo={{ src: "/logo.svg", alt: "McKesson" }}
        account={{ initials: "TR", name: "Tiffany Ritz", detail: "Onboarding Specialist" }}
        notifications={{
          label: "Notifications",
          unread: 3,
          expanded: true,
          panel: (
            <NotificationsPanel
              title="Notifications"
              closeLabel="Close"
              onClose={() => {}}
              sections={[
                {
                  label: "Unread",
                  children: (
                    <NotificationCard
                      unread
                      time="1hr ago"
                      action={<Button variant="tertiary">View</Button>}
                    >
                      Text
                    </NotificationCard>
                  ),
                },
              ]}
            />
          ),
        }}
      />
    </div>
  );
}

// Case Details: the left rail, callouts, panels and their contents, in each state.
function DetailGallery() {
  return (
    <DetailLayout
      nav={
        <SideNav
          label="Case sections"
          header={<SideNavTitle title="Lakeshore Orthopedics" eyebrow="Case OB-10388" />}
        >
          <SideNavAccordion title="Owners" footer={<TextButton>View all contacts</TextButton>}>
            <SideNavPerson label="Owner" name="Tiffany Ritz" strong />
          </SideNavAccordion>
          <SideNavSection label="Case">
            <SideNavAnchor href="/overview" active count={4} icon={HomeStorageGlyph}>
              Overview
            </SideNavAnchor>
            <SideNavAnchor href="/data" count={1} urgent>
              Data verification
            </SideNavAnchor>
            <SideNavAnchor href="/documents">Documents</SideNavAnchor>
          </SideNavSection>
          <SideNavSection label="Functions">
            <SideNavAnchor href="/credit" meta="In review" tone="blue">
              Credit & Underwriting
            </SideNavAnchor>
            <SideNavAnchor href="/gpo" meta="Not ready">
              GPO Enrollment
            </SideNavAnchor>
          </SideNavSection>
        </SideNav>
      }
    >
      <Panel title="Needs attention" count={2} description="What needs you on this case.">
        <PanelCard>
          <StepList
            labels={{ done: "done", current: "Next", todo: "not started", blocked: "blocked" }}
            steps={[
              { label: "Customer intake complete", state: "done" },
              { label: "Credit documents received", state: "current" },
              { label: "Ready for credit review", state: "todo" },
              { label: "Credit decision complete", state: "blocked", note: "Declined" },
            ]}
          />
          <DetailList>
            <DetailRow label="Target go-live" note="In 25 days">
              Jan 1, 2027
            </DetailRow>
            <DetailRow label="Created">Nov 30, 2026</DetailRow>
          </DetailList>
          <Initials name="Dr. Dana Lee" />
          <Initials name="Tom Reilly" size="sm" />
          {(["blue", "amber", "red", "teal", "gray"] as const).map((tone) => (
            <StatusDot key={tone} tone={tone} />
          ))}
          <PanelHeading>Issues to review</PanelHeading>
          <PanelHeading size="sm">Configuration</PanelHeading>
          <PanelText>Supporting text.</PanelText>
          <FieldError>Choose one.</FieldError>
        </PanelCard>
      </Panel>
      <OverviewGallery />
    </DetailLayout>
  );
}

const STEP_LABELS = { done: "done", current: "Next", todo: "not started", blocked: "blocked" };

function OverviewGallery() {
  return (
    <PageSections>
      <PageSection title="Action items" description="Here's what's happening right now.">
        <Alert type="paused" size="l" live={false} title="Waiting on customer">
          Customer side
        </Alert>
        <Alert
          type="error"
          live={false}
          title="Tax ID failed validation"
          actions={<Button variant="tertiary">Review</Button>}
          actionsAlign="end"
        >
          The EIN does not match.
        </Alert>
      </PageSection>
      <PageSection title="At a glance">
        <Carousel label="At a glance" labels={{ previous: "Previous", next: "Next" }}>
          <GlanceTile
            fit
            title="Customer team"
            footer={
              <TileFooter>
                <TextButton>View all</TextButton>
              </TileFooter>
            }
          >
            <TilePerson name="Dr. Amit Patel" title="Physician owner" />
            <TileDivider />
            <TileState label="Active" detail="Signed in 1 day ago" />
            <TileText>Active</TileText>
            <TileContacts>
              <TileContact href="tel:123-456-7890" icon={<svg />} label="Call">
                123-456-7890
              </TileContact>
            </TileContacts>
          </GlanceTile>
          <GlanceTile
            title="Dates & SLA"
            aside={<StatusBadge tone="on_track">On Track</StatusBadge>}
          >
            <dl>
              <TileFact label="Go-live target" note="In 25 days">
                Jan 1, 2027
              </TileFact>
            </dl>
            <TileRows>
              <TileRow label="Opportunity">
                <TileRecordLink href="https://example.com">OPP-10388</TileRecordLink>
              </TileRow>
              <TileRow label="Underwriting case" muted>
                Not created
              </TileRow>
            </TileRows>
            <TileEntries>
              <TileEntry who="System" when="Dec 6, 7:59 AM">
                Invitation sent
              </TileEntry>
            </TileEntries>
          </GlanceTile>
        </Carousel>
      </PageSection>
      <PageSection title="Progress by function">
        <ul>
          {(["on_track", "at_risk", "overdue"] as const).map((tone) => (
            <ProgressCard
              key={tone}
              label="Credit & Underwriting"
              percent={36}
              tone={tone}
              status={<StatusBadge tone={tone}>Status</StatusBadge>}
              statusLabel="Status"
              note="Awaiting credit decision"
            />
          ))}
        </ul>
        <ProgressCircle percent={50} tone="on_track" label="Half" />
      </PageSection>
      <PageSection title="Handoff readiness">
        <Milestones>
          <MilestoneColumn
            title="Credit"
            count="1 / 4"
            status={<Pill tone="blue">In progress</Pill>}
          >
            <StepList
              connected
              labels={STEP_LABELS}
              steps={[
                { label: "Customer intake complete", state: "done" },
                { label: "Credit documents received", state: "current" },
                { label: "Ready for credit review", state: "todo" },
                { label: "Credit decision complete", state: "blocked", note: "Declined" },
              ]}
            />
          </MilestoneColumn>
          <MilestoneColumn title="GPO enrollment">
            <StepList connected labels={STEP_LABELS} steps={[{ label: "Signed", state: "todo" }]} />
          </MilestoneColumn>
        </Milestones>
      </PageSection>
    </PageSections>
  );
}

describe("rendered component classes", () => {
  it("all compile to CSS against the design tokens", async () => {
    const { container } = render(
      <>
        <Gallery />
        <QueueGallery />
        <DetailGallery />
        {/* SideNavLink draws the same item as SideNavAnchor above (router-links.test.tsx). */}
        <TextArea id="note" label="Note" helperText="Kept with the case" />
        <TextArea id="reason" label="Reason" errorText="Add a reason." disabled />
        <SimpleDropdown>Sort by</SimpleDropdown>
        <SimpleDropdown flipped>Sort by</SimpleDropdown>
        <PanelText id="why">Held until the record is complete.</PanelText>
      </>,
    );
    const classes = new Set<string>();
    container.querySelectorAll("[class]").forEach((el) => {
      for (const c of (el.getAttribute("class") ?? "").split(/\s+/)) {
        if (c && !MARKERS.has(c)) classes.add(c);
      }
    });
    expect(classes.size).toBeGreaterThan(50);

    const compiler = await compile(`@import "tailwindcss";\n@import "../styles.css";`, {
      base: here,
      onDependency: () => {},
    });
    // One build for every class, then a text check: a class is known when Tailwind emits a rule for it.
    // The selector is the class with every character except letters, digits, "-" and "_" escaped.
    const escapeClass = (c: string) => c.replace(/[^A-Za-z0-9_-]/g, (ch) => `\\${ch}`);
    const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const css = compiler.build([...classes]);
    // The selector must not just be the start of a longer one (".p-1" inside ".p-10" or ".p-1\.5"): the character
    // after it must not continue a class name (a letter, digit, "-", "_" or an escaping "\").
    const emitted = (c: string) =>
      new RegExp(`\\.${escapeRegExp(escapeClass(c))}(?![A-Za-z0-9_\\\\-])`).test(css);
    const unknown = [...classes].filter((c) => !emitted(c));
    expect(unknown).toEqual([]);
    // Compiles every component with Tailwind: about 2s alone, several times that when the whole
    // repo's suites run side by side.
  }, 30_000);
});
