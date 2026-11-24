import { useForm } from "@tanstack/react-form";

interface EmailFormProps {
  onSubmit: (email: string) => Promise<void>;
  error: string;
  submitLabel: string;
  pendingLabel: string;
}

// The email-only form shared by the Okta sign-in page and the local mock login.
export function EmailForm({ onSubmit, error, submitLabel, pendingLabel }: EmailFormProps) {
  const form = useForm({
    defaultValues: { email: "" },
    onSubmit: async ({ value }) => onSubmit(value.email.trim()),
  });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        e.stopPropagation();
        void form.handleSubmit();
      }}
      className="flex flex-col gap-4"
    >
      <div>
        <label htmlFor="email" className="text-text-secondary mb-1 block text-sm font-medium">
          Email
        </label>
        <form.Field name="email">
          {(field) => (
            <input
              id="email"
              type="email"
              autoComplete="email"
              value={field.state.value}
              onChange={(e) => field.handleChange(e.target.value)}
              onBlur={field.handleBlur}
              placeholder="you@company.com"
              required
              className="rounded-input border-border bg-surface text-text-primary placeholder:text-text-secondary focus:ring-primary block w-full border px-3 py-2 text-base focus:outline-none focus:ring-2"
            />
          )}
        </form.Field>
      </div>
      {error && (
        <p role="alert" className="rounded-input bg-error-bg text-error-text px-3 py-2 text-sm">
          {error}
        </p>
      )}
      <form.Subscribe selector={(state) => state.isSubmitting}>
        {(isSubmitting) => (
          <button
            type="submit"
            disabled={isSubmitting}
            className="rounded-button bg-cta text-cta-text hover:bg-cta-hover cursor-pointer px-6 py-3 font-bold transition-colors duration-150 disabled:opacity-50"
          >
            {isSubmitting ? pendingLabel : submitLabel}
          </button>
        )}
      </form.Subscribe>
    </form>
  );
}
