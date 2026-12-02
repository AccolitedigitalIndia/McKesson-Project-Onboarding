// Author: Mehzabeen Malik
//
// Page shell for screens before sign-in (Figma "CR - UI Sign In - Create
// Account", 1:2059 and siblings): logo header, photo panel with a rounded
// top-right corner on the left, a white card centred in the space on the
// right, and the footer at the bottom. Copy, links and images come from the
// app as props, so the package holds no app text.

import type { ReactNode } from "react";
import { TextAnchor, TextLink } from "./TextLink";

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
  /** The page footer: an <UnauthFooter>, the same on every screen. */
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
      <UnauthHeader logo={logo} />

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
          {/* Beside the photo, the card and the footer share one column (Figma's nested
              grid, 2496:2245), centred across the space. The card sits centred in the
              free height... */}
          <main className="flex flex-1 items-center justify-center py-10 lg:py-16">
            <div className="rounded-(--unauth-panel-radius) bg-surface-default max-w-(--unauth-column-width) sm:px-(--unauth-card-padding-x) sm:py-(--unauth-card-padding-y) w-full px-6 py-10">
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

/**
 * The 72px logo header of every page before sign-in (Figma 1:2061): the
 * 160px logo, 80px from the left on desktop, on blue-10.
 */
export function UnauthHeader({ logo }: { logo: { src: string; alt: string } }) {
  return (
    <header className="bg-(--unauth-header-bg) relative flex h-[72px] shrink-0 items-center px-6 lg:px-20">
      <img src={logo.src} alt={logo.alt} width={160} height={22} className="h-[22px] w-[160px]" />
    </header>
  );
}

/**
 * A footer link: `to` for a page in the app (router navigation, same tab),
 * `href` for an external URL (opens a new tab; unset shows plain text).
 */
export type FooterLink = { label: string } & (
  | { to: string; href?: never }
  | { href: string | undefined; to?: never }
);

/**
 * The footer of every screen before sign-in (Figma 1:1739): the copyright,
 * then the links spread across the card's 577px column, underlined in link blue.
 * The app passes the copy and links, so every unauthenticated page shows
 * the same footer.
 */
export function UnauthFooter({
  copyright,
  links,
  navLabel = "Help and legal",
}: {
  copyright: string;
  links: FooterLink[];
  navLabel?: string;
}) {
  return (
    <footer className="max-w-(--unauth-column-width) mx-auto flex w-full flex-col gap-2 pb-7">
      <p className="type-body-l text-content-brand">{copyright}</p>
      <nav aria-label={navLabel}>
        <ul className="flex flex-wrap justify-between gap-x-4 gap-y-1">
          {links.map((link) => (
            <li key={link.label}>
              {link.to !== undefined ? (
                <TextLink variant="secondary" underline to={link.to}>
                  {link.label}
                </TextLink>
              ) : (
                <TextAnchor variant="secondary" underline href={link.href}>
                  {link.label}
                </TextAnchor>
              )}
            </li>
          ))}
        </ul>
      </nav>
    </footer>
  );
}

/** Legal or notice text (14/24, Light Gray): put inline TextAnchors in it. */
export function LegalText({ children }: { children: ReactNode }) {
  return <p className="type-body-m text-(--unauth-legal-fg)">{children}</p>;
}
