import type { SelectHTMLAttributes } from "react";

interface SelectOption {
  value: string;
  label: string;
}

interface SelectFieldProps extends SelectHTMLAttributes<HTMLSelectElement> {
  options: SelectOption[];
  placeholder?: string;
  error?: boolean;
}

export function SelectField({
  options,
  placeholder,
  error,
  disabled,
  className,
  ...props
}: SelectFieldProps) {
  // Ensure uncontrolled selects start at the empty placeholder rather than
  // silently pre-selecting the first real option (e.g. "healthcare_network").
  const effectiveDefaultValue =
    placeholder && props.value === undefined && props.defaultValue === undefined ? "" : undefined;

  return (
    <div className="relative">
      <select
        defaultValue={effectiveDefaultValue}
        disabled={disabled}
        {...props}
        className={[
          "rounded-input bg-surface w-full appearance-none border px-4 py-2.5 pr-10",
          "text-text-primary text-base",
          "outline-none transition-colors duration-150",
          "focus:border-primary focus:ring-2",
          error ? "border-error focus:ring-error" : "border-border focus:ring-primary",
          disabled ? "text-text-disabled cursor-not-allowed opacity-60" : "",
          className ?? "",
        ]
          .filter(Boolean)
          .join(" ")}
      >
        {placeholder && (
          <option value="" disabled hidden>
            {placeholder}
          </option>
        )}
        {options.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>

      <ChevronDownIcon />
    </div>
  );
}

function ChevronDownIcon() {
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
      className="text-primary pointer-events-none absolute right-3 top-1/2 -translate-y-1/2"
    >
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}
