import { getEnv } from "@lasso/api-types";

// External destinations on the sign-in screens, from configuration. Links
// still TBC render as plain text until set; the contact links default to
// McKesson's contact page.
// Only https: and mailto: links are rendered; anything else (javascript:,
// data:, a typo) is treated as unset.
function optionalUrl(key: string): string | undefined {
  const value = getEnv(key, "").trim();
  return /^(https:\/\/|mailto:)/i.test(value) ? value : undefined;
}

const CONTACT_US_URL = "https://www.mckesson.com/contact-us/";

export const SIGNIN_LINKS = {
  get helpCentre() {
    return optionalUrl("VITE_HELP_CENTRE_URL");
  },
  // "Contact Us" / "Contact McKesson": McKesson's contact page by default.
  get contactMcKesson() {
    return urlOr("VITE_CONTACT_MCKESSON_URL", CONTACT_US_URL);
  },
  get contactRepresentative() {
    return optionalUrl("VITE_CONTACT_REPRESENTATIVE_URL");
  },
  get support() {
    return optionalUrl("VITE_SUPPORT_URL");
  },
  // "Contact IT Support": the same contact page by default.
  get itSupport() {
    return urlOr("VITE_IT_SUPPORT_URL", CONTACT_US_URL);
  },
};

// McKesson's legal pages (external; open in a new tab). Defaults are the
// published McKesson URLs; each can be overridden per environment.
function urlOr(key: string, fallback: string): string {
  return optionalUrl(key) ?? fallback;
}

export const LEGAL_LINKS = {
  get privacyNotice() {
    return urlOr("VITE_PRIVACY_NOTICE_URL", "https://www.mckesson.com/utility/privacy-notice/");
  },
  get termsOfUse() {
    return urlOr("VITE_TERMS_OF_USE_URL", "https://www.mckesson.com/utility/terms-of-use/");
  },
  get doNotSell() {
    return urlOr(
      "VITE_DO_NOT_SELL_URL",
      "https://privacyportal.onetrust.com/webform/599133ba-bafa-4e24-8173-6e59b6c96dab/f081c4ff-0e3b-4d07-a79f-30effc0fc255",
    );
  },
};
