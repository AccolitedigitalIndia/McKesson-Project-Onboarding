// Author: Mehzabeen Malik
//
// A legal document (terms, privacy notice…) on the portal's legal page
// template. The text comes from the BFF, which reads it from the configured
// content source (McKesson.com today) and sanitises it to an allow-list, so
// it is rendered as HTML. While it loads, or if it can't be loaded, the page
// keeps its title and says so. A document that is a form (Do Not Sell) comes
// with an embedUrl instead, shown in a frame.

import type { LegalDocumentSlug } from "@mckesson/api-types";
import { Alert, LegalEmbed, LegalSection, StatusMessage, TextButton } from "@mckesson/ui";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import { LEGAL_PAGE, NEW_TAB } from "../../content/signinCopy";
import { useLegalDocument } from "../../hooks/legal/useLegalDocument";
import { LegalDocumentError } from "../../services/legalApi";
import { LegalPageLayout } from "./LegalPageLayout";

export function LegalDocumentPage({ slug }: { slug: LegalDocumentSlug }) {
  const { data, error, isPending, isFetching, refetch } = useLegalDocument(slug);
  const contentRef = useLegalLinks(data);

  if (isPending) {
    return (
      <LegalPageLayout title={LEGAL_PAGE.titles[slug]}>
        <StatusMessage>{LEGAL_PAGE.loading}</StatusMessage>
      </LegalPageLayout>
    );
  }

  // Only when there is nothing to show: a failed background refetch keeps the
  // document already loaded (TanStack Query keeps `data` and sets `error`).
  if (!data) {
    const reference = error instanceof LegalDocumentError ? error.reference : undefined;
    return (
      <LegalPageLayout title={LEGAL_PAGE.titles[slug]}>
        <Alert>
          {LEGAL_PAGE.unavailable}
          {reference && (
            <>
              <br />
              {LEGAL_PAGE.reference(reference)}
            </>
          )}
        </Alert>
        <div>
          <TextButton chevron="right" aria-disabled={isFetching} onClick={() => void refetch()}>
            {LEGAL_PAGE.retry}
          </TextButton>
        </div>
      </LegalPageLayout>
    );
  }

  return (
    <LegalPageLayout title={data.title} lastUpdated={data.lastUpdated ?? undefined}>
      {/* display: contents keeps the sections in the template's column spacing. */}
      <div ref={contentRef} className="contents">
        {data.sections.map((section, index) => (
          <LegalSection key={index} heading={section.heading ?? undefined} html={section.html} />
        ))}
        {/* A form rather than text (Do Not Sell: OneTrust's request form). */}
        {data.embedUrl && <LegalEmbed src={data.embedUrl} title={data.title} />}
      </div>
    </LegalPageLayout>
  );
}

// Links inside the fetched text: one to another portal page navigates in the
// app instead of reloading it, and one that opens a new tab says so to screen
// readers (the BFF marks those with target="_blank").
function useLegalLinks(data: unknown) {
  const ref = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    for (const link of root.querySelectorAll<HTMLAnchorElement>('a[target="_blank"]')) {
      if (link.querySelector("[data-new-tab]")) continue;
      const label = document.createElement("span");
      label.className = "sr-only";
      label.dataset.newTab = "";
      label.textContent = ` ${NEW_TAB}`;
      link.append(label);
    }

    function onClick(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = (event.target as Element | null)?.closest("a");
      const href = link?.getAttribute("href");
      if (!link || link.target || !href?.startsWith("/") || href.startsWith("//")) return;
      event.preventDefault();
      void navigate({ href });
    }
    root.addEventListener("click", onClick);
    return () => root.removeEventListener("click", onClick);
  }, [data, navigate]);

  return ref;
}
