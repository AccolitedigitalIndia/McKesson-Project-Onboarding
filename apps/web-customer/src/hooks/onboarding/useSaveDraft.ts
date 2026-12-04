import { useMutation } from "@tanstack/react-query";
import type { SaveRequest, SaveResponse } from "@onboard/api-types";
import { saveOnboardingDraft, type ApiError } from "../../services/onboardingApi";

export function useSaveDraft() {
  return useMutation<SaveResponse, ApiError, SaveRequest>({
    mutationFn: saveOnboardingDraft,
  });
}
