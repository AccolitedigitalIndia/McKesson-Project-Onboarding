// Author: Mehzabeen Malik
//
// Page template for messages to someone already signed in: no permission, a
// role still being set up, a page they can't open, an unexpected error
// (Figma "UI - Sign In and Create Account", 2533:3995). The white header has
// the logo and the signed-in account; a white card is centred on the blue-10
// page with an H4 title, M Regular text and the actions (a full-width button,
// then a link). The app passes all copy and the account.

import type { ReactNode } from "react";
import {
  AppHeader,
  type AccountMenuItem,
  type AccountSummary,
  type HeaderNotifications,
} from "./AppHeader";
import { Heading } from "./Typography";

export interface StatusPageProps {
  logo: { src: string; alt: string };
  /** The signed-in account for the header; omit when it isn't known. */
  account?: AccountSummary;
  /** The header's notifications button; omit for none. */
  notifications?: HeaderNotifications;
  /** Choices under the header's account, e.g. "Sign out". */
  accountMenu?: AccountMenuItem[];
  /** The message, the page's h1; it takes focus when the page opens. */
  title: string;
  /** Supporting text under the title. */
  description?: ReactNode;
  /** The actions: a full-width `Button` / `ButtonAnchor`, then a link or `TextButton`. */
  children?: ReactNode;
}

/**
 * A message to a signed-in user on its own page (2533:3995): the card is
 * 608px with 48/64px padding, 8px between title and text, 24px before the
 * actions and 10px between them, centred on the screen.
 */
export function StatusPage({
  logo,
  account,
  notifications,
  accountMenu,
  title,
  description,
  children,
}: StatusPageProps) {
  return (
    <div className="bg-(--app-page-bg) text-(--status-card-title) flex min-h-screen flex-col">
      <AppHeader
        logo={logo}
        account={account}
        notifications={notifications}
        accountMenu={accountMenu}
      />
      {/* Extra space below (the header's 72px) centres the card on the whole screen, as drawn. */}
      <main className="flex flex-1 items-center justify-center px-4 pb-28 pt-10">
        <div className="bg-(--status-card-bg) rounded-(--status-card-radius) max-w-(--status-card-width) sm:px-(--status-card-padding-x) sm:py-(--status-card-padding-y) flex w-full flex-col items-center gap-6 px-6 py-10 text-center">
          <div className="flex flex-col gap-2">
            <Heading>{title}</Heading>
            {description && (
              <div className="type-body-m text-(--status-card-body)">{description}</div>
            )}
          </div>
          {children && <div className="flex w-full flex-col items-center gap-2.5">{children}</div>}
        </div>
      </main>
    </div>
  );
}
