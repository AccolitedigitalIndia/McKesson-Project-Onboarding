import { LEGAL } from "../../content/signinCopy";
import { LEGAL_LINKS } from "../../lib/signinLinks";
import { TextLink } from "../TextLink";

// "By logging in, you understand and agree to the Terms of Use and Privacy
// Notice." (Figma 1:2090: 14/24 regular, Light Gray · 100, inline links).
export function LegalLine() {
  return (
    <p className="text-text-legal type-body-m">
      {LEGAL.agreePrefix}
      <TextLink variant="inline" href={LEGAL_LINKS.termsOfUse}>
        {LEGAL.termsOfUse}
      </TextLink>
      {LEGAL.agreeMiddle}
      <TextLink variant="inline" href={LEGAL_LINKS.privacyNotice}>
        {LEGAL.privacyNotice}
      </TextLink>
      {LEGAL.agreeSuffix}
    </p>
  );
}
