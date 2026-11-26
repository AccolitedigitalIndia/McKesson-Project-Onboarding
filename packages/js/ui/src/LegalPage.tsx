// Author: Mehzabeen Malik
//
// Page template for legal content: terms of use, privacy notices and the like
// (Figma "UI - Sign In and Create Account", 2535:4230). The blue-10 logo
// header, an optional link back, then a 607px column centred on white: the
// title (H4), the "last updated" line (Eyebrow S) and the sections, each a
// bold M heading over M Regular paragraphs, all in Navy · 100. Links in the
// text are underlined in the text colour. The footer slot takes the same
// footer as every other page before sign-in. The app passes all copy.

import { useId, type ReactNode } from "react";
import { cx } from "./cx";
import { Heading } from "./Typography";
import { UnauthHeader } from "./UnauthLayout";

export interface LegalPageProps {
  /** The header logo, as in UnauthLayout. */
  logo: { src: string; alt: string };
  /** The link above the text, e.g. `<TextLink to="/login" chevron="left">`. */
  back?: ReactNode;
  /** The document's title, the page's h1. */
  title: string;
  /** The "last updated" line: the label is set in capitals, the date as written. */
  lastUpdated?: { label: string; date: string };
  /** The page footer: an <UnauthFooter>, the same on every page before sign-in. */
  footer?: ReactNode;
  /** The document: one or more <LegalSection>s. */
  children: ReactNode;
}

export function LegalPage({ logo, back, title, lastUpdated, footer, children }: LegalPageProps) {
  return (
    <div className="bg-(--legal-page-bg) text-(--legal-fg) flex min-h-screen flex-col">
      <UnauthHeader logo={logo} />
      {back && <div className="flex px-6 pt-8 lg:px-20">{back}</div>}
      <main className="flex-1 px-6 pb-20 pt-10 lg:pt-[66px]">
        <article className="max-w-(--legal-content-width) mx-auto flex flex-col gap-6">
          <Heading>{title}</Heading>
          <div className="flex flex-col gap-4">
            {lastUpdated && (
              <p className="text-eyebrow-s">
                <span className="uppercase">{lastUpdated.label}</span> {lastUpdated.date}
              </p>
            )}
            <div className="gap-(--legal-section-gap) flex flex-col">{children}</div>
          </div>
        </article>
      </main>
      {footer && <div className="px-6">{footer}</div>}
    </div>
  );
}

export interface LegalSectionProps {
  /** The section's heading, e.g. "1.1. Introduction and Acceptance". */
  heading?: ReactNode;
  /** Paragraphs (`<p>`), lists, tables, `<strong>` and links; they take the legal text style. */
  children?: ReactNode;
  /**
   * The section's text as HTML, for content from a CMS or another site.
   * It is inserted as given: pass only HTML already sanitised to an
   * allow-list (the BFF's legal documents are). Shown after `children`.
   */
  html?: string;
}

/**
 * One section of a legal document. Plain elements inside are styled too, so
 * text from a CMS works as well as JSX: `<a>` is underlined in the text
 * colour, `<ul>` and `<ol>` get bullets and numbers.
 */
export function LegalSection({ heading, children, html }: LegalSectionProps) {
  const headingId = useId();
  return (
    <section
      aria-labelledby={heading ? headingId : undefined}
      className={cx(
        "type-body-m gap-(--legal-paragraph-gap) flex flex-col",
        "[&_a]:text-(--legal-link-fg) [&_a]:underline",
        "[&_ol]:list-decimal [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:pl-6",
        // Tables (not in Figma): ruled in Navy · 20; a wide one scrolls sideways.
        "[&_table]:block [&_table]:max-w-full [&_table]:border-collapse [&_table]:overflow-x-auto",
        "[&_td]:border-(--legal-table-border) [&_th]:border-(--legal-table-border) [&_td]:border [&_th]:border",
        "[&_td]:p-2 [&_td]:align-top [&_th]:p-2 [&_th]:text-left [&_th]:align-top [&_th]:font-bold",
      )}
    >
      {heading && (
        <h2 id={headingId} className="font-bold">
          {heading}
        </h2>
      )}
      {children}
      {/* display: contents, so the HTML's paragraphs take the section's spacing. */}
      {html !== undefined && (
        <div className="contents" dangerouslySetInnerHTML={{ __html: html }} />
      )}
    </section>
  );
}

export interface LegalEmbedProps {
  /** The page to show, e.g. OneTrust's Do Not Sell request form (https). */
  src: string;
  /** What the frame holds, for screen readers (usually the page title). */
  title: string;
}

/**
 * A page from another service shown in the legal page's column, for legal
 * content that is a form rather than text (OneTrust's privacy request form).
 * The page runs in its own sandboxed frame and talks to its own service; the
 * site's Content-Security-Policy must allow its origin in `frame-src`.
 */
export function LegalEmbed({ src, title }: LegalEmbedProps) {
  return (
    <iframe
      src={src}
      title={title}
      referrerPolicy="strict-origin-when-cross-origin"
      sandbox="allow-scripts allow-forms allow-same-origin allow-popups allow-popups-to-escape-sandbox"
      className="h-(--legal-embed-height) block w-full border-0"
    />
  );
}
