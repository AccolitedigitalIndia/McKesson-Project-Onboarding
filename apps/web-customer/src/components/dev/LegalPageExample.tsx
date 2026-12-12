// Author: Mehzabeen Malik
//
// /dev/legal-page: the legal page template filled with sample text, to see
// the whole page as it ships. Development builds only, like the gallery.

import { LegalSection, TextLink } from "@mckesson/ui";
import { LegalPageLayout } from "../legal/LegalPageLayout";

export function LegalPageExample() {
  return (
    <LegalPageLayout
      title="Terms of Use"
      lastUpdated="May 12, 2023"
      back={
        <TextLink to="/dev/design-system" hash="legal-page" chevron="left">
          Back to the design system
        </TextLink>
      }
    >
      <LegalSection heading="1.1. Introduction and Acceptance">
        <p>
          Sample text. These terms apply to your use of the site at{" "}
          <a href="https://www.mckesson.com/">www.mckesson.com</a> and the services made available
          through it. Links in the text are underlined in the text colour.
        </p>
        <p>
          PLEASE READ THESE TERMS AND THE{" "}
          <a href="https://www.mckesson.com/utility/privacy-notice/">PRIVACY NOTICE</a> BEFORE USING
          THE SITE.
        </p>
        <p>
          If you use the site on behalf of an organization,{" "}
          <strong>
            you agree to these terms for yourself and for that organization, and confirm you may
            bind it to them.
          </strong>
        </p>
      </LegalSection>
      <LegalSection heading="1.2. Lists">
        <p>Plain lists take bullets or numbers:</p>
        <ul>
          <li>Keep your sign-in details private.</li>
          <li>Tell us at once if you think someone else has used your account.</li>
        </ul>
        <ol>
          <li>Read the terms.</li>
          <li>Accept them to continue.</li>
        </ol>
      </LegalSection>
      <LegalSection heading="1.3. Changes to these terms">
        <p>
          Sample text. We may update these terms. The date at the top of the page shows when they
          last changed.
        </p>
      </LegalSection>
    </LegalPageLayout>
  );
}

export default LegalPageExample;
