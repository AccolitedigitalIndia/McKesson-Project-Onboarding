import type { ReactNode } from "react";
import { LegalText, UnauthFooter, UnauthLayout } from "@mckesson/ui";
import { BRAND, LEGAL } from "../../content/signinCopy";
import { legalLink, SIGNIN_LINKS } from "../../lib/signinLinks";
import { LegalLink } from "../legal/LegalLink";

// The app's copy, links and images wired into @mckesson/ui's unauthenticated
// layout (Figma "CR - UI Sign In - Create Account", 1:2059 and siblings).
// Every page before sign-in uses it, so they all share one footer.

interface SignInLayoutProps {
  children: ReactNode;
  // Legal line at the bottom of the card.
  showLegalLine?: boolean;
  // Soft glow behind the card (most screens; the sign-in design has none).
  glow?: boolean;
}

export function SignInLayout({ children, showLegalLine = false, glow = true }: SignInLayoutProps) {
  return (
    <UnauthLayout
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      photoSrc="/images/signin-photo.jpg"
      glowSrc={glow ? "/images/signin-glow.svg" : undefined}
      cardFooter={showLegalLine ? <LegalLine /> : undefined}
      footer={<SignInFooter />}
    >
      {children}
    </UnauthLayout>
  );
}

// "By logging in, you understand and agree to the Terms of Use and Privacy Notice."
export function LegalLine() {
  return (
    <LegalText>
      {LEGAL.agreePrefix}
      <LegalLink variant="inline" slug="terms-of-use">
        {LEGAL.termsOfUse}
      </LegalLink>
      {LEGAL.agreeMiddle}
      <LegalLink variant="inline" slug="privacy-notice">
        {LEGAL.privacyNotice}
      </LegalLink>
      {LEGAL.agreeSuffix}
    </LegalText>
  );
}

// The footer of every unauthenticated page: copyright, then Do Not Sell My
// Information, Privacy Notice and Terms of Use (the portal's own legal pages,
// except any still on McKesson's site; see legalLink) and Contact Us
// (McKesson's contact page, in a new tab).
export function SignInFooter() {
  return (
    <UnauthFooter
      copyright={BRAND.copyright}
      links={[
        { ...legalLink("do-not-sell"), label: LEGAL.doNotSell },
        { ...legalLink("privacy-notice"), label: LEGAL.privacyNotice },
        { ...legalLink("terms-of-use"), label: LEGAL.termsOfUse },
        { href: SIGNIN_LINKS.contactMcKesson, label: LEGAL.contactUs },
      ]}
    />
  );
}
