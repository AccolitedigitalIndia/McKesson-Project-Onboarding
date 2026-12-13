import { useEffect } from "react";
import { ACCEPTED_DOCUMENT_EXTENSIONS, type RequirementsConfigItem } from "@mckesson/api-types";
import { SectionCard } from "../common/SectionCard";
import { FileUploadZone } from "../common/form/FileUploadZone";
import { useDocumentUpload, type UploadPhase } from "../../hooks/onboarding/useDocumentUpload";

type ZoneStatus = "idle" | "uploading" | "accepted" | "rejected";

function phaseToZoneStatus(phase: UploadPhase): ZoneStatus {
  switch (phase) {
    case "ready":
      return "accepted";
    case "issues_detected":
    case "error":
      return "rejected";
    case "uploading":
    case "accepted":
    case "validating":
      return "uploading";
    default:
      return "idle";
  }
}

interface DocumentUploadSectionProps {
  customerId: string;
  requirement: RequirementsConfigItem;
  /**
   * Fires when the upload phase changes. Wrap in useCallback at the call site
   * to avoid the effect re-triggering on every parent render.
   */
  onStatusChange?: (phase: UploadPhase) => void;
  /** Optional label for the "View Example" link shown in the upload zone. */
  exampleLinkLabel?: string;
  /** Called when the user clicks the "View Example" link. */
  onExampleClick?: () => void;
}

export function DocumentUploadSection({
  customerId,
  requirement,
  onStatusChange,
  exampleLinkLabel,
  onExampleClick,
}: DocumentUploadSectionProps) {
  const { state, uploadFile, reset } = useDocumentUpload(customerId);

  useEffect(() => {
    onStatusChange?.(state.phase);
  }, [state.phase, onStatusChange]);

  const isValidating = state.phase === "validating";
  const hasIssues = state.phase === "issues_detected" && state.issues.length > 0;
  const hasError = state.phase === "error" && !!state.error;

  return (
    <SectionCard>
      <div className="flex flex-col gap-4 p-4">
        {/* Document metadata — sourced from RequirementsConfigItem */}
        <div className="flex flex-col gap-2">
          {requirement.scopeNote && (
            <div className="flex gap-1 text-sm">
              <span className="text-text-secondary shrink-0 font-medium">Where to find it:</span>
              <span className="text-text-secondary">{requirement.scopeNote}</span>
            </div>
          )}
          <div className="flex gap-1 text-sm">
            <span className="text-text-secondary shrink-0 font-medium">Why it is needed:</span>
            <span className="text-text-secondary">{requirement.description}</span>
          </div>
        </div>

        {/* "Verifying document…" overlay for the validating phase.
            FileUploadZone has no validating state, so we layer it on top. */}
        {isValidating && (
          <div
            className="bg-surface-accent rounded-card flex items-center gap-2 px-4 py-3"
            role="status"
            aria-live="polite"
          >
            <SpinnerIcon />
            <span className="text-text-secondary text-sm">Verifying document…</span>
          </div>
        )}

        {/* Upload zone — documentTitle and exampleLinkLabel handled inside FileUploadZone */}
        <FileUploadZone
          acceptedTypes={[...ACCEPTED_DOCUMENT_EXTENSIONS]}
          onFilesSelected={(files) => {
            if (files[0]) uploadFile(files[0]);
          }}
          status={phaseToZoneStatus(state.phase)}
          fileName={state.fileName}
          progress={state.progress}
          documentTitle={requirement.label}
          exampleLinkLabel={exampleLinkLabel}
          onExampleClick={onExampleClick}
        />

        {/* Issues returned by the backend after validation */}
        {hasIssues && (
          <div role="alert" aria-live="assertive">
            <p className="text-error-text mb-1 text-sm font-medium">Issues found:</p>
            <ul className="space-y-1">
              {state.issues.map((issue, i) => (
                // Index key is intentional: issue text may contain special chars
                // and must not be used as a React key (avoids XSS-adjacent patterns).
                <li key={i} className="text-error-text flex items-start gap-2 text-sm">
                  <span className="mt-0.5 shrink-0" aria-hidden="true">
                    •
                  </span>
                  {issue}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Generic error message (size guard, network failure, timeout) */}
        {hasError && (
          <p role="alert" className="text-error-text text-sm">
            {state.error}
          </p>
        )}

        {/* Re-upload affordance after terminal error / rejection */}
        {(hasIssues || hasError) && (
          <button
            type="button"
            onClick={reset}
            className="text-primary hover:text-primary-hover self-start text-sm font-medium underline underline-offset-2 transition-colors duration-150"
          >
            Try again
          </button>
        )}
      </div>
    </SectionCard>
  );
}

function SpinnerIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      className="text-primary h-4 w-4 animate-spin"
      fill="none"
      viewBox="0 0 24 24"
    >
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
      />
    </svg>
  );
}
