interface RadioOptionRowProps {
  label: string;
  description?: string;
  value: string;
  checked: boolean;
  onChange: (value: string) => void;
  name: string;
  id: string;
  disabled?: boolean;
}

export function RadioOptionRow({
  label,
  description,
  value,
  checked,
  onChange,
  name,
  id,
  disabled = false,
}: RadioOptionRowProps) {
  return (
    <div className="flex items-start gap-3 py-3">
      <input
        id={id}
        type="radio"
        name={name}
        value={value}
        checked={checked}
        disabled={disabled}
        onChange={() => onChange(value)}
        className={[
          "accent-primary mt-0.5 h-4 w-4 shrink-0",
          disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer",
        ]
          .filter(Boolean)
          .join(" ")}
      />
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
    </div>
  );
}
