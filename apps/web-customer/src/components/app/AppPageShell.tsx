import type { ReactNode } from "react";
import { APP_SHELL, BRAND, LEGAL } from "../../content/signinCopy";
import { LEGAL_LINKS, SIGNIN_LINKS } from "../../lib/signinLinks";
import { TextAnchor } from "@lasso/ui";

// Shell for the screens right after sign-in (wireframes 0.5, 3.13): logo and
// "OnBoard" on the left, help on the right, legal links in the footer. Visual
// language from the branded sign-in design (418:1712, 429:1790).
export function AppPageShell({ children }: { children: ReactNode }) {
  return (
    <div className="bg-signin-bg text-slate flex min-h-screen flex-col">
      <header className="border-border-light flex h-[72px] shrink-0 items-center justify-between border-b bg-white px-6 lg:px-12">
        <div className="flex items-center gap-3">
          <img
            src="/mckesson-logo.svg"
            alt="McKesson"
            width={150}
            height={20}
            className="h-5 w-[150px]"
          />
          <span aria-hidden="true" className="bg-border h-5 w-px" />
          <span className="text-slate-80 text-base font-medium">{APP_SHELL.product}</span>
        </div>
        <p className="flex items-center gap-2 text-sm">
          <span>{APP_SHELL.needHelp}</span>
          <TextAnchor variant="secondary" underline href={SIGNIN_LINKS.contactMcKesson}>
            {APP_SHELL.contactMcKesson}
          </TextAnchor>
        </p>
      </header>
      <main className="flex flex-1 items-center justify-center px-4 py-16">{children}</main>
      <footer className="border-border-light flex flex-col gap-2 border-t bg-white px-6 py-5 text-sm md:flex-row md:items-center md:justify-between lg:px-12">
        <p>{BRAND.copyright}</p>
        <nav aria-label="Legal">
          <ul className="flex flex-wrap gap-x-6 gap-y-1">
            <li>
              <TextAnchor variant="secondary" underline href={LEGAL_LINKS.privacyNotice}>
                {LEGAL.privacyNotice}
              </TextAnchor>
            </li>
            <li>
              <TextAnchor variant="secondary" underline href={LEGAL_LINKS.termsOfUse}>
                {LEGAL.termsOfUse}
              </TextAnchor>
            </li>
            <li>
              <TextAnchor variant="secondary" underline href={LEGAL_LINKS.doNotSell}>
                {LEGAL.doNotSell}
              </TextAnchor>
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
