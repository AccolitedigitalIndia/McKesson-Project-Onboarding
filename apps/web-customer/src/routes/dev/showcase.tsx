import { createRoute } from "@tanstack/react-router";
import { useCallback, useState } from "react";
import { Route as rootRoute } from "../__root";
import { AppShell } from "../../components/layout/AppShell";
import { Sidebar } from "../../components/layout/Sidebar";
import { AIInsightCard } from "../../components/onboarding/AIInsightCard";
import { DocumentUploadSection } from "../../components/onboarding/DocumentUploadSection";
import { useCustomer, useInsights, type UploadPhase } from "../../hooks/onboarding";
import type { RequirementsConfigItem } from "@mckesson/api-types";
import {
  SectionCard,
  SectionCardHeader,
  DetailRow,
  StatusIndicator,
  ToggleRow,
  RadioOptionRow,
  MessagePreviewBox,
  PrimaryButton,
  SecondaryButton,
  Banner,
} from "../../components/common";
import { CommunicationToneSelector } from "../../components/onboarding/CommunicationToneSelector";
import { ChannelMessagePreview } from "../../components/onboarding/ChannelMessagePreview";
import {
  generateSmsPreview,
  generateEmailPreview,
  type MessageTone,
} from "../../utils/messageTemplates";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/dev/showcase",
  component: ShowcasePage,
});

// Hero customer for demo scenarios — see CLAUDE.md
const DEMO_CUSTOMER_ID = "cust-patel-ophthalmology";

const DEMO_REQUIREMENT: RequirementsConfigItem = {
  id: "dea-license",
  label: "DEA License",
  description: "Required for ordering Schedule II–V controlled substances from McKesson.",
  category: "regulatory_verification",
  scopeNote: "Issued by the DEA. Find it on your DEA registration certificate.",
  fieldRef: null,
  required: true,
  preselected: true,
  appliesToArchetypes: [],
};

function DocumentUploadSectionDemo() {
  const [lastPhase, setLastPhase] = useState<UploadPhase>("idle");
  const handleStatusChange = useCallback((phase: UploadPhase) => setLastPhase(phase), []);

  return (
    <div className="flex flex-col gap-2">
      <DocumentUploadSection
        customerId={DEMO_CUSTOMER_ID}
        requirement={DEMO_REQUIREMENT}
        onStatusChange={handleStatusChange}
        exampleLinkLabel="View example DEA certificate"
        onExampleClick={() => alert("Example clicked")}
      />
      <p className="text-text-secondary text-xs">
        Last phase: <code>{lastPhase}</code>
      </p>
    </div>
  );
}

function ShowcasePage() {
  const { data: customer } = useCustomer(DEMO_CUSTOMER_ID);
  const { data: insights } = useInsights(DEMO_CUSTOMER_ID);
  const [toggle1, setToggle1] = useState(true);
  const [toggle2, setToggle2] = useState(false);
  const [tone, setTone] = useState("professional");
  const [f16Tone, setF16Tone] = useState<MessageTone>("professional");
  const [smsEnabled, setSmsEnabled] = useState(true);
  const [emailEnabled, setEmailEnabled] = useState(true);

  const smsPreview = generateSmsPreview("Dr. Patel", [], f16Tone, "+1 (555) 123-4567");
  const emailPreview = generateEmailPreview("Dr. Patel", [], f16Tone, "dr.patel@patelretina.com");

  return (
    <AppShell
      sidebar={
        <Sidebar currentStep={1}>
          {insights?.[0] && (
            <AIInsightCard
              badge="AI Insight"
              customerName={customer?.businessInfo.legalName ?? ""}
              insightItems={insights[0].summaryBullets}
              sourceText={insights[0].source}
            />
          )}
        </Sidebar>
      }
    >
      <div className="mx-auto flex max-w-4xl flex-col gap-8 pb-12">
        {/* Banners */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Banners</h2>
          <Banner variant="info" title="Information" message="Your onboarding is in progress." />
          <Banner
            variant="success"
            title="Verified"
            message="All regulatory checks passed."
            onDismiss={() => {}}
          />
          <Banner
            variant="warning"
            title="Action Required"
            message="HIN number could not be verified."
            onDismiss={() => {}}
          />
          <Banner
            variant="error"
            title="Submission Failed"
            message="Please try again or contact support."
            onDismiss={() => {}}
          />
        </section>

        {/* Buttons */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Buttons</h2>
          <div className="flex flex-wrap items-center gap-4">
            <PrimaryButton>Confirm & Send Onboarding Link</PrimaryButton>
            <SecondaryButton>Save Draft</SecondaryButton>
            <PrimaryButton disabled>Disabled Primary</PrimaryButton>
            <SecondaryButton disabled>Disabled Secondary</SecondaryButton>
          </div>
        </section>

        {/* StatusIndicator */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Status Indicators</h2>
          <div className="flex items-center gap-6">
            <StatusIndicator status="success" label="Verified" />
            <StatusIndicator status="warning" label="Action required" />
            <StatusIndicator status="error" label="Failed" />
            <StatusIndicator status="pending" label="Pending" />
          </div>
        </section>

        {/* SectionCard + DetailRow */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">SectionCard + DetailRow</h2>
          <SectionCard>
            <SectionCardHeader
              title="Business Information"
              helperLabel="REQUIRED FOR ACCOUNTS >$500K ANNUALLY"
              action={{ label: "Edit", onClick: () => {} }}
            />
            <div className="divide-border divide-y px-6">
              <DetailRow label="Legal Name" value="Patel Ophthalmology LLC" status="success" />
              <DetailRow label="NPI Number" value="1234567890" status="success" />
              <DetailRow label="DEA License" value="BP1234563" status="success" />
              <DetailRow label="HIN" value="Not found" status="warning" />
              <DetailRow label="Tax ID" value="••-•••4321" />
            </div>
          </SectionCard>
        </section>

        {/* ToggleRow */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Toggle Rows</h2>
          <SectionCard>
            <SectionCardHeader title="Financial Documentation" />
            <div className="divide-border divide-y px-6">
              <ToggleRow
                id="toggle-financial"
                label="Financial Statements"
                description="Last 2 years of audited financials"
                helperLabel="Required"
                checked={toggle1}
                onChange={setToggle1}
              />
              <ToggleRow
                id="toggle-credit"
                label="Credit Application"
                checked={toggle2}
                onChange={setToggle2}
              />
              <ToggleRow
                id="toggle-disabled"
                label="Insurance Certificate"
                checked={true}
                onChange={() => {}}
                disabled
              />
            </div>
          </SectionCard>
        </section>

        {/* RadioOptionRow */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Radio Option Rows</h2>
          <SectionCard>
            <SectionCardHeader title="Communication Tone" />
            <div className="divide-border divide-y px-6">
              <RadioOptionRow
                id="tone-professional"
                name="tone"
                value="professional"
                label="Business Professional"
                description="Formal tone suitable for enterprise accounts"
                checked={tone === "professional"}
                onChange={setTone}
              />
              <RadioOptionRow
                id="tone-friendly"
                name="tone"
                value="friendly"
                label="Energetic & Engaging"
                description="Warm, conversational tone for independent practices"
                checked={tone === "friendly"}
                onChange={setTone}
              />
            </div>
          </SectionCard>
        </section>

        {/* F1.6 — CommunicationToneSelector + ChannelMessagePreview */}
        <section className="flex flex-col gap-4">
          <h2 className="text-text-primary text-xl font-semibold">F1.6 — Message Templates</h2>
          <CommunicationToneSelector
            value={f16Tone}
            onChange={setF16Tone}
            aiSuggestedTone="energetic"
          />
          <ChannelMessagePreview
            smsPreview={smsPreview}
            emailPreview={emailPreview}
            smsEnabled={smsEnabled}
            emailEnabled={emailEnabled}
            onToggleSms={setSmsEnabled}
            onToggleEmail={setEmailEnabled}
          />
        </section>

        {/* Document Upload — I1.3 demo; remove when F1.3 wires into step-2.tsx */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Document Upload</h2>
          <DocumentUploadSectionDemo />
        </section>

        {/* MessagePreviewBox */}
        <section className="flex flex-col gap-3">
          <h2 className="text-text-primary text-xl font-semibold">Message Preview</h2>
          <div className="grid grid-cols-2 gap-4">
            <MessagePreviewBox
              type="sms"
              customerName="Dr. Amit Patel"
              content={`Hi Dr. Patel, your McKesson onboarding is ready.\n\nClick here to get started: https://onboard.mckesson.com/abc123`}
            />
            <MessagePreviewBox
              type="email"
              subject="Welcome to McKesson — Next Steps"
              customerName="Dr. Amit Patel"
              content={`Dear Dr. Patel,\n\nThank you for choosing McKesson. Your onboarding portal is ready.\n\nPlease complete your profile at your earliest convenience.`}
            />
          </div>
        </section>
      </div>
    </AppShell>
  );
}
