import type { ReactNode } from "react";
import { APP_SHELL, BRAND, LEGAL } from "../../content/signinCopy";
import { SIGNIN_LINKS } from "../../lib/signinLinks";
import { AppHeader, TextAnchor } from "@mckesson/ui";
import { useSignedInHeader } from "../../hooks/useSignedInHeader";
import { LegalLink } from "../legal/LegalLink";

// Shell for the screens right after sign-in (3.13): the design system's
// signed-in header (Figma 2535:4111: logo, notifications, the account and its
// Sign out menu) and
// legal links in the footer (the portal's /legal pages, or McKesson's site for
// any not brought in yet; Contact Us opens McKesson's site).
export function AppPageShell({ children }: { children: ReactNode }) {
  const header = useSignedInHeader();
  return (
    <div className="bg-(--app-page-bg) text-slate flex min-h-screen flex-col">
      <AppHeader logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }} {...header} />
      <main className="flex flex-1 items-center justify-center px-4 py-16">{children}</main>
      <footer className="border-border-light flex flex-col gap-2 border-t bg-white px-6 py-5 text-sm md:flex-row md:items-center md:justify-between lg:px-12">
        <p>{BRAND.copyright}</p>
        <nav aria-label="Legal">
          <ul className="flex flex-wrap gap-x-6 gap-y-1">
            <li>
              <LegalLink variant="secondary" underline slug="privacy-notice">
                {LEGAL.privacyNotice}
              </LegalLink>
            </li>
            <li>
              <LegalLink variant="secondary" underline slug="terms-of-use">
                {LEGAL.termsOfUse}
              </LegalLink>
            </li>
            <li>
              <LegalLink variant="secondary" underline slug="do-not-sell">
                {LEGAL.doNotSell}
              </LegalLink>
            </li>
            <li>
              <TextAnchor variant="secondary" underline href={SIGNIN_LINKS.contactMcKesson}>
                {APP_SHELL.contactUs}
              </TextAnchor>
            </li>
          </ul>
        </nav>
      </footer>
    </div>
  );
}

export function AppCard({ children }: { children: ReactNode }) {
  return (
    <div className="flex w-full max-w-[480px] flex-col items-center gap-5 rounded-[40px] bg-white px-6 py-11 text-center sm:px-11">
      {children}
    </div>
  );
}
