import { SectionCard } from "../../common/SectionCard";

interface GoLiveDateCardProps {
  label: string;
  date: string;
  note?: string;
}

export function GoLiveDateCard({ label, date, note }: GoLiveDateCardProps) {
  return (
    <SectionCard>
      <div className="flex flex-col gap-1 px-6 py-5">
        <p className="text-text-secondary text-xs font-semibold uppercase tracking-wide">{label}</p>
        <p className="text-text-primary text-2xl font-bold">{date}</p>
        {note && <p className="text-text-secondary text-xs">{note}</p>}
      </div>
    </SectionCard>
  );
}
