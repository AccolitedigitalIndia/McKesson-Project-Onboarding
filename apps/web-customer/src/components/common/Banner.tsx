type BannerVariant = "info" | "success" | "warning" | "error";

interface BannerProps {
  variant: BannerVariant;
  title?: string;
  message: string;
  onDismiss?: () => void;
}

const VARIANT_STYLES: Record<BannerVariant, string> = {
  info: "bg-primary-light border-primary text-text-primary",
  success: "bg-success-bg border-success text-success-text",
  warning: "bg-warning-bg border-warning text-warning-text",
  error: "bg-error-bg border-error text-error-text",
};

const VARIANT_ROLES: Record<BannerVariant, "alert" | "status"> = {
  info: "status",
  success: "status",
  warning: "alert",
  error: "alert",
};

export function Banner({ variant, title, message, onDismiss }: BannerProps) {
  return (
    <div
      role={VARIANT_ROLES[variant]}
      className={["rounded-inner flex items-start gap-3 border-l-4 p-4", VARIANT_STYLES[variant]]
        .filter(Boolean)
        .join(" ")}
    >
      <div className="flex flex-1 flex-col gap-1">
        {title && <p className="text-sm font-semibold">{title}</p>}
        <p className="text-sm">{message}</p>
      </div>

      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss"
          className="shrink-0 cursor-pointer opacity-60 transition-opacity duration-150 hover:opacity-100"
        >
          <CloseIcon />
        </button>
      )}
    </div>
  );
}

function CloseIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M18 6 6 18M6 6l12 12" />
    </svg>
  );
}
