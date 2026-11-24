// Author: Mehzabeen Malik
//
// Page shell for screens before sign-in (Figma "CR - UI Sign In - Create
// Account", 1:2059 and siblings): logo header, photo panel with a rounded
// top-right corner on the left, a white card centred in the space on the
// right, and the footer at the bottom. Copy, links and images come from the
// app as props, so the package holds no app text.

import type { ReactNode } from "react";
import { TextAnchor } from "./TextLink";

export interface UnauthLayoutProps {
  /** The header logo (Figma 1:2061: 160px wide, 80px from the left on desktop). */
  logo: { src: string; alt: string };
  /** The decorative photo for the left panel (hidden on small screens). */
  photoSrc: string;
  /** CSS object-position for the photo crop. */
  photoPosition?: string;
  /** Decorative glow image behind the card; omit for none. */
  glowSrc?: string;
  /** Small product name at the top of the card on mobile, where the photo is hidden. */
  eyebrow?: string;
  /** Content at the bottom of the card, e.g. the legal line. */
  cardFooter?: ReactNode;
  /** The page footer, usually an <UnauthFooter>. */
  footer: ReactNode;
  children: ReactNode;
}

export function UnauthLayout({
  logo,
  photoSrc,
  photoPosition = "41% center",
  glowSrc,
  eyebrow,
  cardFooter,
  footer,
  children,
}: UnauthLayoutProps) {
  return (
    <div className="bg-(--unauth-page-bg) text-content-brand relative flex min-h-screen flex-col overflow-hidden">
      {glowSrc && (
        <img
          src={glowSrc}
          alt=""
          aria-hidden="true"
          width={1368}
          height={1368}
          className="pointer-events-none absolute left-[calc(16.67%-285px)] top-[340px] hidden max-w-none lg:block"
        />
      )}
      <header className="relative flex h-[72px] shrink-0 items-center px-6 lg:px-20">
        <img src={logo.src} alt={logo.alt} width={160} height={22} className="h-[22px] w-[160px]" />
      </header>

      <div className="relative flex flex-1">
        <aside className="rounded-tr-(--unauth-hero-radius) relative hidden w-[42%] max-w-[583px] shrink-0 overflow-hidden lg:block">
          <img
            src={photoSrc}
            alt=""
            className="absolute inset-0 h-full w-full object-cover"
            style={{ objectPosition: photoPosition }}
          />
        </aside>

        <div className="flex min-w-0 flex-1 flex-col px-4 lg:px-10">
          {/* The card takes the free space and sits centred in it... */}
          <main className="flex flex-1 items-center justify-center py-10 lg:py-16">
            <div className="rounded-(--unauth-panel-radius) bg-surface-default w-full max-w-[526px] px-6 py-10 sm:px-16 sm:py-12">
              {eyebrow && (
                <p className="type-eyebrow-s text-content-muted mb-4 lg:hidden">{eyebrow}</p>
              )}
              {children}
              {cardFooter && <div className="mt-8">{cardFooter}</div>}
            </div>
          </main>
          {/* ...and the footer stays at the bottom of the page. */}
          {footer}
        </div>
      </div>
    </div>
  );
}

export interface FooterLink {
  href: string | undefined;
  label: string;
}

/**
 * Footer for screens before sign-in. With a `notice` (sign-in, 1:2096/1:2101):
 * the notice, then the copyright with the links on the right. Without one
 * (1:1739): the copyright, then the links spread across the width.
 */
export function UnauthFooter({
  copyright,
  links,
  notice,
  navLabel = "Help and legal",
}: {
  copyright: string;
  links: FooterLink[];
  notice?: ReactNode;
  navLabel?: string;
}) {
  const linkItems = links.map((link) => (
    <li key={link.label}>
      <TextAnchor variant="secondary" underline href={link.href}>
        {link.label}
      </TextAnchor>
    </li>
  ));
  if (notice) {
    return (
      <footer className="mx-auto flex w-full max-w-[657px] flex-col gap-4 pb-9">
        <p className="type-body-m text-(--unauth-legal-fg)">{notice}</p>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <p className="type-body-l text-content-brand">{copyright}</p>
          <nav aria-label={navLabel}>
            <ul className="flex flex-wrap gap-x-6 gap-y-1">{linkItems}</ul>
          </nav>
        </div>
      </footer>
    );
  }
  return (
    <footer className="mx-auto flex w-full max-w-[657px] flex-col gap-2 pb-7">
      <p className="type-body-l text-content-brand">{copyright}</p>
      <nav aria-label={navLabel}>
        <ul className="flex flex-wrap justify-between gap-x-4 gap-y-1">{linkItems}</ul>
      </nav>
    </footer>
  );
}

/** Legal or notice text (14/24, Light Gray): put inline TextAnchors in it. */
export function LegalText({ children }: { children: ReactNode }) {
  return <p className="type-body-m text-(--unauth-legal-fg)">{children}</p>;
}
