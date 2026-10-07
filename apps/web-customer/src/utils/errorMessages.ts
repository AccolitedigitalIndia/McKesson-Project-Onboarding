import { ApiError } from "../services/onboardingApi";

/**
 * Maps mutation (submit/save) failures to user-facing copy.
 * Always branches on error.status — never on error.message, which may
 * contain server-internal detail text that should not reach the UI.
 */
export function getSubmitErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 409) return "This onboarding has already been submitted.";
    if (err.status === 429) return "Too many requests — please wait a moment and try again.";
    if (err.status >= 500)
      return "A server error occurred. Our team has been notified — please try again.";
  }
  return "Submission failed. Please try again or contact your McKesson representative.";
}

export function getSaveDraftErrorMessage(err: unknown): string {
  if (err instanceof ApiError && err.status >= 500) {
    return "Changes could not be saved — a server error occurred.";
  }
  return "Changes could not be saved. Please try again.";
}
