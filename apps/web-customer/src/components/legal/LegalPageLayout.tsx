// Author: Mehzabeen Malik
//
// The app's logo, back link and footer wired into @mckesson/ui's LegalPage
// template (Figma "UI - Sign In and Create Account", 2535:4230). Any legal
// text the app shows itself (terms, privacy, consent) uses it:
//
//   <LegalPageLayout title="Terms of Use" lastUpdated="May 12, 2023">
//     <LegalSection heading="1. Introduction and Acceptance">
//       <p>…</p>
//     </LegalSection>
//   </LegalPageLayout>

import type { ReactNode } from "react";
import { LegalPage, TextLink } from "@mckesson/ui";
import { LEGAL } from "../../content/signinCopy";
import { authProvider } from "../../lib/auth";
import { SignInFooter } from "../signin/SignInLayout";

interface LegalPageLayoutProps {
  title: string;
  // The date as written, e.g. "May 12, 2023"; omit for no "last updated" line.
  lastUpdated?: string;
  // The link above the text. Defaults to "Back to sign in", or "Back to
  // OnBoard" (home) for someone signed in; pass null for none.
  back?: ReactNode;
  children: ReactNode;
}

export function LegalPageLayout({ title, lastUpdated, back, children }: LegalPageLayoutProps) {
  return (
    <LegalPage
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      back={back === undefined ? <DefaultBackLink /> : back}
      title={title}
      lastUpdated={lastUpdated ? { label: LEGAL.lastUpdated, date: lastUpdated } : undefined}
      footer={<SignInFooter />}
    >
      {children}
    </LegalPage>
  );
}

// The legal pages open from the footer before and after sign-in, so the way
// back depends on which side the reader is on.
function DefaultBackLink() {
  return authProvider.isAuthenticated() ? (
    <TextLink to="/" chevron="left">
      {LEGAL.backToHome}
    </TextLink>
  ) : (
    <TextLink to="/login" chevron="left">
      {LEGAL.backToSignIn}
    </TextLink>
  );
}
