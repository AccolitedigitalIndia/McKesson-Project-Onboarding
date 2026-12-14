// Author: Mehzabeen Malik
//
// A link to a legal document: the portal's /legal page, or McKesson's own site
// in a new tab while it is listed in VITE_LEGAL_EXTERNAL_DOCUMENTS (legalLink).

import type { LegalDocumentSlug } from "@mckesson/api-types";
import { TextAnchor, TextLink, type TextLinkVariant } from "@mckesson/ui";
import type { ReactNode } from "react";
import { legalLink } from "../../lib/signinLinks";

export function LegalLink({
  slug,
  variant,
  underline,
  children,
}: {
  slug: LegalDocumentSlug;
  variant?: TextLinkVariant;
  underline?: boolean;
  children: ReactNode;
}) {
  const link = legalLink(slug);
  return link.href !== undefined ? (
    <TextAnchor variant={variant} underline={underline} href={link.href}>
      {children}
    </TextAnchor>
  ) : (
    <TextLink variant={variant} underline={underline} to="/legal/$slug" params={{ slug }}>
      {children}
    </TextLink>
  );
}
