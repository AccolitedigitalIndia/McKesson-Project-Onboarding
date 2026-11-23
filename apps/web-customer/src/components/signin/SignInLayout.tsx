import type { ReactNode } from "react";
import { BRAND, LEGAL } from "../../content/signinCopy";
import { LEGAL_LINKS, SIGNIN_LINKS } from "../../lib/signinLinks";
import { SignInLink } from "./SignInLink";

interface SignInLayoutProps {
  // Show the legal line at the bottom of the card.
  showLegalLine?: boolean;
  children: ReactNode;
}

// Layout from the branded design (418:1712, refined in 429:1790 and 431:2128):
// logo header, photo panel with a rounded corner on the left, white card
// centred on the right, and the footer pinned to the bottom of the page.
// Copy comes from the wireframes (see content/signinCopy.ts).
export function SignInLayout({ showLegalLine = false, children }: SignInLayoutProps) {
  return (
    <div className="bg-signin-bg text-slate relative flex min-h-screen flex-col overflow-hidden">
      <img
        src="/images/signin-glow.svg"
        alt=""
        aria-hidden="true"
        width={1368}
        height={1368}
        className="pointer-events-none absolute left-[calc(16.67%-285px)] top-[340px] hidden max-w-none lg:block"
      />
      <header className="relative flex h-[72px] shrink-0 items-center px-6 lg:px-20">
        <img
          src="/mckesson-logo.svg"
          alt="McKesson"
          width={160}
          height={22}
          className="h-[22px] w-[160px]"
        />
      </header>

      <div className="relative flex flex-1">
        {/* Photo panel: decorative, no text over it (431:2128); hidden on small screens. */}
        <aside className="relative hidden w-[42%] max-w-[583px] shrink-0 overflow-hidden rounded-tr-[160px] lg:block">
          <img
            src="/images/signin-photo.jpg"
            alt=""
            className="absolute inset-0 h-full w-full object-cover object-[41%_center]"
          />
        </aside>

        <div className="flex min-w-0 flex-1 flex-col px-4 lg:px-10">
          {/* The card takes the free space and sits centred in it... */}
          <main className="flex flex-1 items-center justify-center py-10 lg:py-16">
            <div className="w-full max-w-[526px] rounded-[40px] bg-white px-6 py-10 sm:px-16 sm:py-12">
              {/* Mobile: no photo, so the product name sits at the top of the card. */}
              <p className="text-text-secondary mb-4 text-xs font-medium tracking-[1.04px] lg:hidden">
                {BRAND.eyebrow}
              </p>
              {children}
              {showLegalLine && <SignInLegalLine className="mt-8" />}
            </div>
          </main>
          {/* ...and the footer stays at the bottom of the page. */}
          <SignInFooter />
        </div>
      </div>
    </div>
  );
}

// Legal line inside the card (431:2128).
export function SignInLegalLine({ className = "" }: { className?: string }) {
  return (
    <p className={`text-text-legal text-xs leading-4 ${className}`}>
      {LEGAL.agreePrefix}
      <SignInLink href={LEGAL_LINKS.termsOfUse} weight="regular">
        {LEGAL.termsOfUse}
      </SignInLink>
      {LEGAL.agreeMiddle}
      <SignInLink href={LEGAL_LINKS.privacyNotice} weight="regular">
        {LEGAL.privacyNotice}
      </SignInLink>
      {LEGAL.agreeSuffix}
    </p>
  );
}

// Footer links from 431:2128.
function SignInFooter() {
  const links = [
    { href: LEGAL_LINKS.doNotSell, label: LEGAL.doNotSell },
    { href: LEGAL_LINKS.privacyNotice, label: LEGAL.privacyNotice },
    { href: LEGAL_LINKS.termsOfUse, label: LEGAL.termsOfUse },
    { href: SIGNIN_LINKS.contactMcKesson, label: LEGAL.contactUs },
  ];
  return (
    <footer className="mx-auto flex w-full max-w-[657px] flex-col gap-2 pb-8">
      <p className="text-slate text-base leading-6">{BRAND.copyright}</p>
      <nav aria-label="Help and legal">
        <ul className="flex flex-wrap justify-between gap-x-4 gap-y-1 text-sm font-medium leading-6">
          {links.map((link) => (
            <li key={link.label}>
              <SignInLink href={link.href}>{link.label}</SignInLink>
            </li>
          ))}
        </ul>
      </nav>
    </footer>
  );
}
