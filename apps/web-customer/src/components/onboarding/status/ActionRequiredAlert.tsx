import { StatusIndicator } from "../../common/StatusIndicator";

type WithCta = { ctaLabel: string; onCta: () => void };
type WithoutCta = { ctaLabel?: never; onCta?: never };

type ActionRequiredAlertProps = {
  title: string;
  message: string;
  className?: string;
} & (WithCta | WithoutCta);

export function ActionRequiredAlert({
  title,
  message,
  ctaLabel,
  onCta,
  className,
}: ActionRequiredAlertProps) {
  return (
    <div
      role="alert"
      className={[
        "rounded-inner border-warning bg-warning-bg flex items-start gap-3 border-l-4 p-4",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <div className="mt-0.5 shrink-0">
        <StatusIndicator status="warning" label="Action required" />
      </div>

      <div className="flex flex-1 flex-col gap-2">
        <p className="text-warning-text text-sm font-semibold">{title}</p>
        <p className="text-warning-text text-sm">{message}</p>

        {ctaLabel && onCta && (
          <button
            type="button"
            onClick={onCta}
            className="text-warning-text hover:text-warning mt-1 self-start text-sm font-semibold underline underline-offset-2 transition-colors duration-150"
          >
            {ctaLabel}
          </button>
        )}
      </div>
    </div>
  );
}
