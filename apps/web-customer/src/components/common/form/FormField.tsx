import type { ReactNode } from "react";

interface FormFieldProps {
  label: string;
  htmlFor: string;
  required?: boolean;
  error?: string;
  helperText?: string;
  children: ReactNode;
}

// The error paragraph id is derived as `${htmlFor}-error`.
// Wire it to the child input via aria-describedby so screen readers
// announce inline without a live-region blast on bulk form submit:
//   <TextInput id="archetype" aria-describedby={error ? "archetype-error" : undefined} />
export function FormField({
  label,
  htmlFor,
  required,
  error,
  helperText,
  children,
}: FormFieldProps) {
  const errorId = `${htmlFor}-error`;

  return (
    <div className="flex flex-col">
      <label htmlFor={htmlFor} className="text-text-secondary mb-1 text-sm font-medium">
        {label}
        {required && (
          <span aria-hidden="true" className="text-error ml-0.5">
            *
          </span>
        )}
      </label>

      {children}

      {error ? (
        <p id={errorId} className="text-error mt-1 text-sm">
          {error}
        </p>
      ) : helperText ? (
        <p className="text-text-secondary mt-1 text-sm">{helperText}</p>
      ) : null}
    </div>
  );
}
