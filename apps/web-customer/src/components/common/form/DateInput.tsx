import type { InputHTMLAttributes } from "react";

interface DateInputProps extends InputHTMLAttributes<HTMLInputElement> {
  error?: boolean;
}

export function DateInput({ error, disabled, className, ...props }: DateInputProps) {
  return (
    <input
      type="date"
      disabled={disabled}
      {...props}
      className={[
        "rounded-input bg-surface text-text-primary w-full border px-4 py-2.5 text-base",
        "placeholder:text-text-secondary",
        "outline-none transition-colors duration-150",
        "focus:border-primary focus:ring-2",
        error ? "border-error focus:ring-error" : "border-border focus:ring-primary",
        disabled ? "text-text-disabled cursor-not-allowed opacity-60" : "",
        className ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
    />
  );
}
