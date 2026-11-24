import type { ReactNode } from "react";
import { LegalText, TextAnchor, UnauthFooter, UnauthLayout } from "@lasso/ui";
import { BRAND, LEGAL } from "../../content/signinCopy";
import { LEGAL_LINKS, SIGNIN_LINKS } from "../../lib/signinLinks";

// The app's copy, links and images wired into @lasso/ui's unauthenticated
// layout (Figma "CR - UI Sign In - Create Account", 1:2059 and siblings).

interface SignInLayoutProps {
  children: ReactNode;
  // Legal line at the bottom of the card.
  showLegalLine?: boolean;
  // "notice": the sign-in screen's footer (Do Not Sell notice, then the
  // copyright with Contact Us). "links": the other screens' footer.
  footer?: "notice" | "links";
  // Soft glow behind the card (most screens; the sign-in design has none).
  glow?: boolean;
}

export function SignInLayout({
  children,
  showLegalLine = false,
  footer = "links",
  glow = true,
}: SignInLayoutProps) {
  return (
    <UnauthLayout
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      photoSrc="/images/signin-photo.jpg"
      glowSrc={glow ? "/images/signin-glow.svg" : undefined}
      cardFooter={showLegalLine ? <LegalLine /> : undefined}
      footer={footer === "notice" ? <NoticeFooter /> : <LinksFooter />}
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
      <TextAnchor variant="inline" href={LEGAL_LINKS.termsOfUse}>
        {LEGAL.termsOfUse}
      </TextAnchor>
      {LEGAL.agreeMiddle}
      <TextAnchor variant="inline" href={LEGAL_LINKS.privacyNotice}>
        {LEGAL.privacyNotice}
      </TextAnchor>
      {LEGAL.agreeSuffix}
    </LegalText>
  );
}

function NoticeFooter() {
  return (
    <UnauthFooter
      copyright={BRAND.copyright}
      notice={
        <>
          {LEGAL.doNotSellPrefix}
          <TextAnchor variant="inline" href={LEGAL_LINKS.doNotSell}>
            {LEGAL.doNotSell}
          </TextAnchor>
          {LEGAL.doNotSellSuffix}
        </>
      }
      links={[{ href: SIGNIN_LINKS.contactMcKesson, label: LEGAL.contactUs }]}
    />
  );
}

function LinksFooter() {
  return (
    <UnauthFooter
      copyright={BRAND.copyright}
      links={[
        { href: LEGAL_LINKS.doNotSell, label: LEGAL.doNotSell },
        { href: LEGAL_LINKS.privacyNotice, label: LEGAL.privacyNotice },
        { href: LEGAL_LINKS.termsOfUse, label: LEGAL.termsOfUse },
        { href: SIGNIN_LINKS.contactMcKesson, label: LEGAL.contactUs },
      ]}
    />
  );
}
