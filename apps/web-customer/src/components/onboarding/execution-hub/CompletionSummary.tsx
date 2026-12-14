import type { StatusVariant } from "@mckesson/api-types";
import { DetailRow, SectionCard, SectionCardHeader } from "../../common";

export interface SummaryField {
  label: string;
  value: string;
  status?: StatusVariant;
}

export interface SummarySection {
  id: string;
  title: string;
  fields: SummaryField[];
}

interface CompletionSummaryProps {
  sections: SummarySection[];
}

export function CompletionSummary({ sections }: CompletionSummaryProps) {
  if (!sections.length) return null;

  return (
    <div className="flex flex-col gap-6">
      {sections.map((section) => (
        <SectionCard key={section.id}>
          <SectionCardHeader title={section.title} />
          <div className="divide-border divide-y px-6">
            {section.fields.map((field) => (
              <DetailRow
                key={field.label}
                label={field.label}
                value={field.value}
                status={field.status}
              />
            ))}
          </div>
        </SectionCard>
      ))}
    </div>
  );
}
