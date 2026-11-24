import { useEffect, useRef, type ReactNode } from "react";
import { SHELL } from "../../content/staffCopy";
import { STAFF_LINKS } from "../../lib/config";
import { TextLink } from "./ui";

// Shell for the staff access screens (wireframes 1.4, 1.6, 1.7, 1.8): logo and
// "OnBoard" on the left, Help on the right, legal links in the footer.
export function StaffPageShell({ children }: { children: ReactNode }) {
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
          <span className="text-slate-80 text-base font-medium">{SHELL.product}</span>
        </div>
        <span className="text-sm">
          <TextLink href={STAFF_LINKS.help}>{SHELL.help}</TextLink>
        </span>
      </header>
      <main className="flex flex-1 items-center justify-center px-4 py-16">{children}</main>
      <footer className="border-border-light flex flex-col gap-2 border-t bg-white px-6 py-5 text-sm md:flex-row md:items-center md:justify-between lg:px-12">
        <p>{SHELL.copyright}</p>
        <nav aria-label="Legal">
          <ul className="flex flex-wrap gap-x-6 gap-y-1">
            <li>
              <TextLink href={STAFF_LINKS.privacyNotice}>{SHELL.privacyNotice}</TextLink>
            </li>
            <li>
              <TextLink href={STAFF_LINKS.termsOfUse}>{SHELL.termsOfUse}</TextLink>
            </li>
            <li>
              <TextLink href={STAFF_LINKS.contactUs}>{SHELL.contactUs}</TextLink>
            </li>
          </ul>
        </nav>
      </footer>
    </div>
  );
}

// Card with a heading that takes focus when the screen appears (WCAG 2.4.3).
export function StaffCard({ title, children }: { title: string; children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div className="flex w-full max-w-[480px] flex-col items-center gap-5 rounded-[40px] bg-white px-6 py-11 text-center sm:px-11">
      <h1 ref={ref} tabIndex={-1} className="text-2xl font-medium leading-8 outline-none">
        {title}
      </h1>
      {children}
    </div>
  );
}
