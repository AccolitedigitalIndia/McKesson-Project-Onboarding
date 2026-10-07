import type { InputHTMLAttributes } from "react";

interface TextInputProps extends InputHTMLAttributes<HTMLInputElement> {
  error?: boolean;
}

export function TextInput({ error, disabled, className, ...props }: TextInputProps) {
  return (
    <input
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
