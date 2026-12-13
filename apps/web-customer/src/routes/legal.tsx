// Author: Mehzabeen Malik
//
// /legal/<slug>: the portal's legal pages (Terms of Use, Privacy Notice, Do
// Not Sell My Information), linked from the footer of every page before
// sign-in. Public: __root.tsx lets /legal/* open without signing in.

import { LegalDocumentSlugEnum } from "@mckesson/api-types";
import { Alert } from "@mckesson/ui";
import { createRoute } from "@tanstack/react-router";
import { LegalDocumentPage } from "../components/legal/LegalDocumentPage";
import { LegalPageLayout } from "../components/legal/LegalPageLayout";
import { LEGAL_PAGE } from "../content/signinCopy";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/legal/$slug",
  component: LegalRoute,
});

function LegalRoute() {
  const { slug } = Route.useParams();
  const parsed = LegalDocumentSlugEnum.safeParse(slug);
  if (!parsed.success) {
    return (
      <LegalPageLayout title={LEGAL_PAGE.notFoundTitle}>
        <Alert type="info">{LEGAL_PAGE.notFound}</Alert>
      </LegalPageLayout>
    );
  }
  // Keyed so moving between documents starts each page fresh (focus, links).
  return <LegalDocumentPage key={parsed.data} slug={parsed.data} />;
}
