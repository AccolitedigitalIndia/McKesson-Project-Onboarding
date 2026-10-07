import { SectionCard, SectionCardHeader } from "../../common/SectionCard";
import { StatusBadge } from "./StatusBadge";

const GPO_ROWS = [
  {
    manufacturer: "AMGEN",
    status: "Pending",
    timeline: "Not Available yet",
    owner: "GPO Enrollment Team",
  },
  {
    manufacturer: "Genentech (Ophthalmic - Lucentis/Vabysmo)",
    status: "Pending",
    timeline: "Once HIN available",
    owner: "GPO Enrollment Team",
  },
];

// GPO enrollment has no corresponding ActivationStage in the PoC pipeline, so
// there is no stages prop — rows and statuses are static placeholder content.
export function GPOEnrollmentTab() {
  return (
    <SectionCard>
      <SectionCardHeader
        title="Group Purchasing (GPO) Enrollment"
        helperLabel="Pending completion"
      />
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-border bg-surface-header border-b">
              <th className="text-text-secondary px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide">
                Manufacturer
              </th>
              <th className="text-text-secondary px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide">
                Status
              </th>
              <th className="text-text-secondary px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide">
                Timeline
              </th>
              <th className="text-text-secondary px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide">
                Owner
              </th>
            </tr>
          </thead>
          <tbody className="divide-border divide-y">
            {GPO_ROWS.map((row) => (
              <tr key={row.manufacturer}>
                <td className="text-text-primary px-6 py-4 font-medium">{row.manufacturer}</td>
                <td className="px-6 py-4">
                  <StatusBadge status="blocked" labelOverride={row.status} />
                </td>
                <td className="text-text-secondary px-6 py-4">{row.timeline}</td>
                <td className="text-text-secondary px-6 py-4">{row.owner}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </SectionCard>
  );
}
