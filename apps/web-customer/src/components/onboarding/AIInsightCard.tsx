import { SparkleIcon } from "../icons/SparkleIcon";

interface AIInsightCardProps {
  customerName: string;
  insightItems: string[];
  sourceText: string;
  badge?: string;
}

export function AIInsightCard({
  customerName,
  insightItems,
  sourceText,
  badge,
}: AIInsightCardProps) {
  return (
    <div className="bg-surface-muted border-cta rounded-card flex flex-col gap-6 border p-6">
      {badge && (
        <div className="bg-mack-badge-bg border-cta rounded-badge flex w-fit items-center gap-2 border px-2.5 py-0.5">
          <SparkleIcon />
          <span className="text-slate text-xs font-medium">{badge}</span>
        </div>
      )}

      <p className="text-slate text-base font-semibold">{customerName}</p>

      {insightItems.length > 0 && (
        <ul className="flex flex-col gap-1">
          {insightItems.slice(0, 10).map((item) => (
            <li key={item} className="text-slate flex items-start gap-2 text-sm">
              <span
                className="bg-teal-dark mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full"
                aria-hidden="true"
              />
              {item}
            </li>
          ))}
        </ul>
      )}

      <p className="text-text-secondary text-xs font-medium">{sourceText}</p>
    </div>
  );
}
