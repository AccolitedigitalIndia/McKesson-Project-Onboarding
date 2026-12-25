import { createRoute } from "@tanstack/react-router";
import { useState, useMemo } from "react";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { useOnboardingDraft, type ToneOption } from "../../store/onboardingDraft";
import { useRequirementsConfigQuery, useSaveDraftMutation } from "../../hooks/useOnboardingQueries";
import { useSubmitOnboarding } from "../../hooks/onboarding";
import {
  generateSmsPreview,
  generateEmailPreview,
  type MessageTone,
} from "../../utils/messageTemplates";
import { CommunicationToneSelector } from "../../components/onboarding/CommunicationToneSelector";
import { ChannelMessagePreview } from "../../components/onboarding/ChannelMessagePreview";
import {
  SectionCard,
  SectionCardHeader,
  DetailRow,
  Banner,
  PrimaryButton,
  SecondaryButton,
} from "../../components/common";
import { getSubmitErrorMessage, getSaveDraftErrorMessage } from "../../utils/errorMessages";
import type { Archetype } from "@mckesson/api-types";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/step-3",
  component: Step3Page,
});

const TONE_MAP: Record<ToneOption, MessageTone> = {
  business_professional: "professional",
  energetic_engaging: "energetic",
};

const TONE_REVERSE_MAP: Record<MessageTone, ToneOption> = {
  professional: "business_professional",
  energetic: "energetic_engaging",
};

function SpinnerIcon() {
  return (
    <svg aria-hidden="true" className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
      />
    </svg>
  );
}

function RequirementChip({ label }: { label: string }) {
  return (
    <span className="border-primary bg-primary-light text-slate inline-block rounded-full border px-3 py-1 text-xs font-medium">
      {label}
    </span>
  );
}

function Step3Page() {
  const { customer, customerId, goBack } = useOnboardingNav();
  const { state, dispatch } = useOnboardingDraft();

  // All hooks called unconditionally before any conditional returns
  const archetype: Archetype = customer?.archetype ?? "other";
  const { data: requirementsConfig, isLoading: reqLoading } = useRequirementsConfigQuery(archetype);

  const saveDraft = useSaveDraftMutation();
  const submitMutation = useSubmitOnboarding();

  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState(false);

  const selectedRequirements = useMemo(() => {
    if (!requirementsConfig) return [];
    return requirementsConfig.filter((item) =>
      item.id in state.pendingToggles ? state.pendingToggles[item.id] : item.preselected,
    );
  }, [requirementsConfig, state.pendingToggles]);

  const primaryContact =
    customer?.contacts.find((c) => c.role === "primary") ?? customer?.contacts[0];
  const contactPhone = primaryContact?.phone ?? undefined;
  const contactEmail = primaryContact?.email ?? undefined;
  // PoC ONLY — inline edit on the email row writes into state.recipientEmail;
  // fall back to the seed contact email when the presenter hasn't overridden.
  const effectiveRecipientEmail = state.recipientEmail ?? contactEmail;

  const messageTone = TONE_MAP[state.selectedTone];

  const smsPreview = useMemo(
    () =>
      generateSmsPreview(
        customer?.businessInfo.legalName ?? "",
        selectedRequirements,
        messageTone,
        contactPhone,
      ),
    [customer, selectedRequirements, messageTone, contactPhone],
  );

  const emailPreview = useMemo(
    () =>
      generateEmailPreview(
        customer?.businessInfo.legalName ?? "",
        selectedRequirements,
        messageTone,
        effectiveRecipientEmail,
      ),
    [customer, selectedRequirements, messageTone, effectiveRecipientEmail],
  );

  const canSend = state.selectedChannels.sms || state.selectedChannels.email;
  const isBusy = saveDraft.isPending || submitMutation.isPending;

  // Security guard: prevent PII rendering if URL param drifts from the loaded customer record.
  // Backend enforces ownership; this is defense-in-depth only.
  if (customer && customer.id !== customerId) {
    return (
      <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
        <Banner variant="error" message="Customer mismatch — please refresh the page." />
      </div>
    );
  }

  async function handleSubmit() {
    setSubmitError(null);
    try {
      await saveDraft.mutateAsync({
        customerId,
        step: "review",
        data: {
          tone: state.selectedTone,
          channels_sms: state.selectedChannels.sms,
          channels_email: state.selectedChannels.email,
        },
      });
      dispatch({ type: "MARK_SAVED" });
      // PoC ONLY — only forward email fields when (a) the channel is enabled,
      // (b) the user explicitly overrode the recipient via inline edit, and
      // (c) the override actually differs from the seeded contact email.
      // Omitting fields lets the backend short-circuit without contacting
      // ACS at all (route returns emailSendStatus: "skipped").
      const userEditedEmail = Boolean(
        state.recipientEmail && state.recipientEmail !== contactEmail,
      );
      const emailFields =
        state.selectedChannels.email && userEditedEmail && state.recipientEmail
          ? {
              recipientEmail: state.recipientEmail,
              emailSubject: emailPreview.subject,
              emailBody: emailPreview.content,
            }
          : {};
      await submitMutation.mutateAsync({ customerId, ...emailFields });
      setSubmitSuccess(true);
    } catch (err) {
      setSubmitError(getSubmitErrorMessage(err));
    }
  }

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
      {/* Header */}
      <div className="bg-sidebar-gradient rounded-card px-8 py-6">
        <p className="text-sidebar-muted mb-1 text-xs font-normal uppercase tracking-[0.12em]">
          Step 3 of 3
        </p>
        <h1 className="text-surface text-xl font-semibold">Review & Send</h1>
        <p className="text-sidebar-muted mt-1 text-sm">
          Review your configuration and send the onboarding link to your customer.
        </p>
      </div>

      {/* Save-draft failure — non-blocking */}
      <div aria-live="polite">
        {saveDraft.isError && (
          <Banner
            variant="warning"
            title="Draft not saved"
            message={getSaveDraftErrorMessage(saveDraft.error)}
          />
        )}
      </div>

      {/* Journey Summary */}
      <SectionCard>
        <SectionCardHeader title="Journey Summary" />
        <div className="divide-border divide-y px-6">
          <DetailRow label="Customer" value={customer?.businessInfo.legalName ?? "—"} />
          <DetailRow
            label="Primary Contact"
            value={primaryContact ? `${primaryContact.firstName} ${primaryContact.lastName}` : "—"}
          />
          <DetailRow label="Phone" value={contactPhone ?? "—"} />
          <DetailRow label="Email" value={contactEmail ?? "—"} />
        </div>

        <div className="border-border border-t px-6 pb-6 pt-4">
          <p className="text-text-secondary mb-3 text-xs font-medium uppercase tracking-wide">
            Selected Requirements
          </p>
          {reqLoading ? (
            <p className="text-text-secondary text-sm">Loading requirements…</p>
          ) : selectedRequirements.length === 0 ? (
            <p className="text-text-secondary text-sm">No requirements configured.</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {selectedRequirements.map((req) => (
                <RequirementChip key={req.id} label={req.label} />
              ))}
            </div>
          )}
        </div>
      </SectionCard>

      {/* Communication Tone */}
      <CommunicationToneSelector
        value={messageTone}
        onChange={(tone) => dispatch({ type: "SET_TONE", payload: TONE_REVERSE_MAP[tone] })}
      />

      {/* Channel & Message Preview */}
      <ChannelMessagePreview
        smsPreview={smsPreview}
        emailPreview={emailPreview}
        smsEnabled={state.selectedChannels.sms}
        emailEnabled={state.selectedChannels.email}
        onToggleSms={(enabled) => dispatch({ type: "SET_CHANNELS", payload: { sms: enabled } })}
        onToggleEmail={(enabled) => dispatch({ type: "SET_CHANNELS", payload: { email: enabled } })}
        onSaveEmail={(email) =>
          dispatch({ type: "SET_RECIPIENT_EMAIL", payload: email || undefined })
        }
      />
      {state.selectedChannels.email && (
        <p className="text-text-secondary text-sm">
          The invite email itself is a standard McKesson message with the onboarding link; the
          preview above shows the tone of your outreach, not the exact email text.
        </p>
      )}

      {/* Launch-ready confirmation */}
      {canSend && !submitSuccess && (
        <Banner
          variant="success"
          message="Ready to send — your onboarding link will be delivered to the selected channels."
        />
      )}

      {/* Post-submit banners. Persistent aria-live wrapper so the screen
          reader announces whichever banner is rendered. Submit is terminal
          here (Back + Send disable on success) so copy avoids suggesting
          a recovery path that doesn't exist. The success banner is
          deliberately neutral about channels — channel outcomes are
          conveyed by the per-status banners below. emailSendStatus and
          the recipient that was actually sent are read straight off the
          TanStack Query mutation (data + variables) rather than mirrored
          in local useState — one source of truth, no manual sync. */}
      <div aria-live="polite" className="flex flex-col gap-4">
        {submitSuccess && (
          <Banner
            variant="success"
            title="Onboarding submitted"
            message="Your onboarding has been submitted."
          />
        )}
        {/* PoC ONLY — email-status banners only fire on the failure paths
            because we only call ACS when the user explicitly overrode the
            recipient. Successful sends and unedited "skipped" go silent.
            "skipped" with a recipient sent means nothing was sent: the
            address is not on record for this customer, or the onboarding
            was already submitted (an idempotent re-submit sends nothing). */}
        {submitSuccess &&
          submitMutation.data?.emailSendStatus === "skipped" &&
          submitMutation.variables?.recipientEmail && (
            <Banner
              variant="warning"
              title="Invite email not sent"
              message="Onboarding submitted, but no invite was sent: the address is not on record for this customer, or the onboarding had already been submitted."
            />
          )}
        {submitSuccess && submitMutation.data?.emailSendStatus === "failed" && (
          <Banner
            variant="warning"
            title="Invite email not sent"
            message="Onboarding submitted, but the invite email could not be sent."
          />
        )}
        {submitSuccess && submitMutation.data?.emailSendStatus === "skipped_non_deliverable" && (
          <Banner
            variant="warning"
            title="Reserved demo recipient"
            message={
              submitMutation.variables?.recipientEmail
                ? `Onboarding submitted. The recipient address (${submitMutation.variables.recipientEmail}) is on a reserved demo domain, so no invite was sent.`
                : "Onboarding submitted. The recipient address is on a reserved demo domain, so no invite was sent."
            }
          />
        )}
        {submitError && (
          <Banner variant="error" message={submitError} onDismiss={() => setSubmitError(null)} />
        )}
      </div>

      {/* Navigation */}
      <div className="flex justify-between">
        <SecondaryButton onClick={goBack} disabled={isBusy || submitSuccess}>
          Back
        </SecondaryButton>
        <PrimaryButton onClick={handleSubmit} disabled={!canSend || isBusy || submitSuccess}>
          {isBusy ? (
            <span className="flex items-center gap-2">
              <SpinnerIcon />
              Sending…
            </span>
          ) : (
            "Confirm & Send Onboarding Link"
          )}
        </PrimaryButton>
      </div>
    </div>
  );
}
