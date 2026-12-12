// Author: Mehzabeen Malik

import type { LegalDocumentSlug } from "@mckesson/api-types";
import { useQuery } from "@tanstack/react-query";
import { fetchLegalDocument, LegalDocumentError } from "../../services/legalApi";

export const legalDocumentQueryKey = (slug: LegalDocumentSlug) => ["legalDocument", slug] as const;

// Legal text changes rarely and the BFF caches it, so keep it for the visit.
export function useLegalDocument(slug: LegalDocumentSlug) {
  return useQuery({
    queryKey: legalDocumentQueryKey(slug),
    queryFn: () => fetchLegalDocument(slug),
    staleTime: 30 * 60 * 1000,
    // Retry a network failure once. When the BFF answered (404, or 503 when it
    // has no copy of the text), trying again at once would not help.
    retry: (failures, error) => !(error instanceof LegalDocumentError) && failures < 1,
  });
}
