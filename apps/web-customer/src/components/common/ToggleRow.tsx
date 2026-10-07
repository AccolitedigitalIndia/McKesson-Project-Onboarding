interface ToggleRowProps {
  label: string;
  description?: string;
  helperLabel?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  id: string;
}

export function ToggleRow({
  label,
  description,
  helperLabel,
  checked,
  onChange,
  disabled = false,
  id,
}: ToggleRowProps) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      {/* Label + description */}
      <div className="flex flex-col gap-0.5">
        <label
          htmlFor={id}
          className={[
            "text-sm font-medium",
            disabled ? "text-text-disabled cursor-not-allowed" : "text-text-primary cursor-pointer",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          {label}
        </label>
        {description && <span className="text-text-secondary text-xs">{description}</span>}
      </div>

      {/* Right side: helper label + toggle */}
      <div className="flex shrink-0 items-center gap-3">
        {helperLabel && (
          <span className="text-text-secondary text-xs font-medium uppercase tracking-wide">
            {helperLabel}
          </span>
        )}

        {/* Toggle pill — styled via Tailwind peer utilities */}
        <label className="relative inline-flex cursor-pointer items-center">
          <input
            id={id}
            type="checkbox"
            role="switch"
            aria-checked={checked}
            checked={checked}
            disabled={disabled}
            onChange={(e) => onChange(e.target.checked)}
            className="peer sr-only"
          />
          {/* Track */}
          <div
            className={[
              "h-6 w-10 cursor-pointer rounded-full transition-colors duration-150",
              "peer-focus-visible:ring-primary peer-focus-visible:ring-2 peer-focus-visible:ring-offset-2",
              disabled ? "cursor-not-allowed opacity-50" : "",
              checked ? "bg-primary" : "bg-border",
            ]
              .filter(Boolean)
              .join(" ")}
            aria-hidden="true"
          />
          {/* Thumb */}
          <div
            className={[
              "bg-surface pointer-events-none absolute top-1 h-4 w-4 rounded-full shadow transition-transform duration-150",
              checked ? "translate-x-5" : "translate-x-1",
            ]
              .filter(Boolean)
              .join(" ")}
            aria-hidden="true"
          />
        </label>
      </div>
    </div>
  );
}
