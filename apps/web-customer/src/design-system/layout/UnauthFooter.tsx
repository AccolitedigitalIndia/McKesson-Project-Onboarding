import { BRAND, LEGAL } from "../../content/signinCopy";
import { LEGAL_LINKS, SIGNIN_LINKS } from "../../lib/signinLinks";
import { TextLink } from "../TextLink";

// Footer for screens before sign-in. Two arrangements from the design:
//   "notice" (sign-in, 1:2096/1:2101): the Do Not Sell sentence, then the
//            copyright with Contact Us on the right. Terms and Privacy are in
//            the card's legal line on that screen.
//   "links"  (other screens, e.g. 1:1739): the copyright, then Do Not Sell,
//            Privacy Notice, Terms of Use and Contact Us.
export type UnauthFooterVariant = "notice" | "links";

export function UnauthFooter({ variant = "links" }: { variant?: UnauthFooterVariant }) {
  if (variant === "notice") {
    return (
      <footer className="mx-auto flex w-full max-w-[657px] flex-col gap-4 pb-9">
        <p className="text-text-legal type-body-m">
          {LEGAL.doNotSellPrefix}
          <TextLink variant="inline" href={LEGAL_LINKS.doNotSell}>
            {LEGAL.doNotSell}
          </TextLink>
          {LEGAL.doNotSellSuffix}
        </p>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <p className="text-navy-100 type-body-l">{BRAND.copyright}</p>
          <TextLink href={SIGNIN_LINKS.contactMcKesson}>{LEGAL.contactUs}</TextLink>
        </div>
      </footer>
    );
  }

  const links = [
    { href: LEGAL_LINKS.doNotSell, label: LEGAL.doNotSell },
    { href: LEGAL_LINKS.privacyNotice, label: LEGAL.privacyNotice },
    { href: LEGAL_LINKS.termsOfUse, label: LEGAL.termsOfUse },
    { href: SIGNIN_LINKS.contactMcKesson, label: LEGAL.contactUs },
  ];
  return (
    <footer className="mx-auto flex w-full max-w-[657px] flex-col gap-2 pb-7">
      <p className="text-navy-100 type-body-l">{BRAND.copyright}</p>
      <nav aria-label="Help and legal">
        <ul className="flex flex-wrap justify-between gap-x-4 gap-y-1">
          {links.map((link) => (
            <li key={link.label}>
              <TextLink href={link.href}>{link.label}</TextLink>
            </li>
          ))}
        </ul>
      </nav>
    </footer>
  );
}
