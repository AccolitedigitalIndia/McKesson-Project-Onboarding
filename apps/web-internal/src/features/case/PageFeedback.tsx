import { Alert } from "@mckesson/ui";
import type { ReactNode } from "react";
import { CASE } from "../../content/caseCopy";
import type { QueueApiError } from "../../lib/queueApi";

/** What a Case Details page says above its content.
 *
 * `error`: the page's last refresh failed while it still shows what it loaded before, so the
 * person is told the content may be out of date. (A 404 means the case left the role's queue:
 * the page shell already says so.)
 *
 * `saved` / `children`: what was just done. They sit in a region that is on the page from the
 * start, so a screen reader announces the message when it appears; a region created together
 * with its message is often not announced. */
export function PageFeedback({
  error,
  saved,
  children,
}: {
  error?: QueueApiError | null;
  saved?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <>
      {error && error.status !== 404 && (
        <Alert type="warning">
          {CASE.refreshFailed}
          {error.reference && ` ${CASE.reference(error.reference)}`}
        </Alert>
      )}
      <div aria-live="polite" className="contents">
        {saved ? (
          <Alert type="success" live={false}>
            {saved}
          </Alert>
        ) : null}
        {children}
      </div>
    </>
  );
}
