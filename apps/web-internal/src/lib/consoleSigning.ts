/** The DocuSign signing of flow v2.4 (Steps S42 and S45): one document per signing request, each confirmed by its
 *  own DocuSign webhook (`docusign.signature.checked`). The signer task holds every document of its packet and
 *  closes when each one it requires is signed. In the engine the webhook confirms a document version, so the
 *  console plays a signature as the signed document coming in (`portal.document.uploaded`, the manual override):
 *  the simulated DocuSign check then sends the webhook itself. Used by "Play an event" and Fast forward. */
import type { WfTask } from "@mckesson/api-types";

export interface SigningPacket {
  step: string;
  taskTitle: string;
  documents: readonly { documentType: string; name: string }[];
}

export const SIGNING_PACKETS: readonly SigningPacket[] = [
  {
    step: "S42",
    taskTitle: "Signer: sign the Credit forms in DocuSign",
    documents: [
      { documentType: "credit_application", name: "Credit application" },
      { documentType: "personal_guarantee", name: "Personal guarantee (optional)" },
    ],
  },
  {
    step: "S45",
    taskTitle: "Signer: sign the GPO forms in DocuSign",
    documents: [
      { documentType: "gpo_enrollment_form", name: "GPO enrollment form" },
      { documentType: "declaration_merck", name: "Manufacturer declaration: Merck" },
      { documentType: "declaration_pfizer", name: "Manufacturer declaration: Pfizer" },
    ],
  },
];

/** The facts the draft workflow sets for a packet document: signed and waiting for DocuSign's check, confirmed. */
export const pendingFact = (documentType: string): string => `sg_${documentType}_pending`;
export const signedFact = (documentType: string): string => `sg_${documentType}_signed`;

export interface SigningRow {
  step: string;
  documentType: string;
  name: string;
}

/** The documents still to sign: those of a packet whose signer task is open, neither signed and waiting for
 *  DocuSign's check nor confirmed. */
export function signingRows(
  facts: Readonly<Record<string, boolean>>,
  tasks: readonly WfTask[],
): SigningRow[] {
  const rows: SigningRow[] = [];
  for (const packet of SIGNING_PACKETS) {
    const open = tasks.some((t) => t.step === packet.step && t.title.startsWith(packet.taskTitle));
    if (!open) continue;
    for (const doc of packet.documents) {
      if (facts[signedFact(doc.documentType)] || facts[pendingFact(doc.documentType)]) continue;
      rows.push({ step: packet.step, ...doc });
    }
  }
  return rows;
}
