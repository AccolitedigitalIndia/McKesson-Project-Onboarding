import { Banner } from "./Banner";
import { SecondaryButton } from "./Button";
import { ApiError } from "../../services/onboardingApi";

/**
 * Displays a user-friendly error state for failed TanStack Query fetches.
 *
 * Usage contract for step pages:
 *   if (isLoading) return <SkeletonCard />;
 *   if (isError)   return <ErrorFallback error={error} onRetry={refetch} />;
 *   return <StepContent data={data} />;
 *
 * Never renders raw error messages or API detail strings — always maps to
 * friendly copy so internal system information cannot leak to the UI.
 */

interface ErrorFallbackProps {
  error: Error;
  onRetry: () => void;
}

const STATUS_MESSAGES: Record<number, string> = {
  401: "Your session has expired. Please sign in again.",
  403: "You don't have permission to view this.",
  404: "The requested data could not be found.",
  413: "The file you uploaded is too large.",
  422: "The submitted data could not be validated.",
};

// Friendly copy for an error, never the server's text (also used by the root error page).
export function toUserMessage(error: Error): string {
  if (error instanceof ApiError) {
    if (error.status in STATUS_MESSAGES) return STATUS_MESSAGES[error.status];
    if (error.status >= 500) return "A server error occurred. Please try again.";
  }
  return "An unexpected error occurred. Please try again.";
}

export function ErrorFallback({ error, onRetry }: ErrorFallbackProps) {
  return (
    <div className="flex flex-col gap-4">
      <Banner variant="error" title="Something went wrong" message={toUserMessage(error)} />
      <div>
        <SecondaryButton onClick={onRetry}>Try again</SecondaryButton>
      </div>
    </div>
  );
}
