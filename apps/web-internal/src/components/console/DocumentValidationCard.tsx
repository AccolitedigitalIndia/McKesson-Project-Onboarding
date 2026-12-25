import type { WfWorkflowDetail } from "@mckesson/api-types";
import { STANDING_TEXT, fileFor, teamDocumentRows } from "../../lib/consoleDocuments";
import { useUploadDocument } from "../../lib/wfConsoleApi";
import { Card, ConsoleButton, DataTable, Muted, errorText } from "./consoleParts";

/** The playback page's validation of the documents of a team intake: where each document stands, and the
 *  upload that raises the event (portal.document.uploaded). The check is SIMULATED: a file whose name has
 *  "bad", "fail" or "blurry" in it fails. */
export function DocumentValidationCard({ detail }: { detail: WfWorkflowDetail }) {
  const upload = useUploadDocument();
  const rows = teamDocumentRows(detail.facts);
  if (rows.length === 0) return null;
  return (
    <Card title="Documents of the team intakes: validation">
      <Muted>
        Each team uploads the document its form lists. The upload sends the event &quot;document
        uploaded&quot; to the workflow engine, which starts the validations. The validation is
        SIMULATED.
      </Muted>
      <DataTable
        head={["Team", "Document", "Where it stands", "Fire the event"]}
        rows={rows.map(({ doc, standing }) => {
          const canUpload = standing === "waiting" || standing === "failed";
          const send = (passes: boolean) =>
            upload.mutate({
              onboardingId: detail.onboarding_id,
              documentType: doc.documentType,
              fileName: fileFor(doc.documentType, passes),
            });
          return {
            key: doc.documentType,
            cells: [
              doc.team,
              <b key="n">{doc.name}</b>,
              STANDING_TEXT[standing],
              <span key="a" className="flex flex-wrap gap-2">
                <ConsoleButton disabled={!canUpload || upload.isPending} onClick={() => send(true)}>
                  All validations pass
                </ConsoleButton>
                <ConsoleButton
                  disabled={!canUpload || upload.isPending}
                  onClick={() => send(false)}
                >
                  A validation fails: the member can upload again
                </ConsoleButton>
              </span>,
            ],
          };
        })}
      />
      {upload.error ? <Muted>{errorText(upload.error)}</Muted> : null}
      <Muted>
        The validation service is unavailable: the engine retries and raises an alert. No task,
        nobody reviews the document. This outcome is not simulated here.
      </Muted>
    </Card>
  );
}
