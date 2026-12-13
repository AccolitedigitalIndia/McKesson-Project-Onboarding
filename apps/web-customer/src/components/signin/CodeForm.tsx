import { CODE_SCREEN } from "../../content/signinCopy";
import {
  Alert,
  Button,
  CodeInput,
  Heading,
  Intro,
  StatusMessage,
  StepLabel,
  TextButton,
} from "@mckesson/ui";

export interface CodeError {
  title?: string;
  text: string;
}

interface CodeFormProps {
  // "Step 3 of 3" above the heading, in activation.
  stepLabel?: string;
  title: string;
  intro: string;
  code: string;
  onCodeChange: (code: string) => void;
  error: CodeError | null;
  status: string | null;
  submitting: boolean;
  resending: boolean;
  submitLabel: string;
  onSubmit: () => void;
  onResend: () => void;
  focusToken: number;
}

// The emailed-code form shared by 3.4 (sign-in) and 2.2/2.9 (activation).
// Layout from Figma 1:943, error state 1:982: the banner sits above the boxes
// and the boxes turn red.
export function CodeForm({
  stepLabel,
  title,
  intro,
  code,
  onCodeChange,
  error,
  status,
  submitting,
  resending,
  submitLabel,
  onSubmit,
  onResend,
  focusToken,
}: CodeFormProps) {
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
      className="flex flex-col gap-6"
    >
      <div className="flex flex-col gap-2">
        {stepLabel && <StepLabel>{stepLabel}</StepLabel>}
        <Heading>{title}</Heading>
        <Intro>{intro}</Intro>
      </div>
      <div className="flex flex-col gap-8">
        {error && (
          <Alert id="code-error" title={error.title}>
            {error.text}
          </Alert>
        )}
        <CodeInput
          value={code}
          onChange={onCodeChange}
          label={CODE_SCREEN.codeLabel}
          digitLabel={CODE_SCREEN.digitLabel}
          invalid={Boolean(error)}
          describedBy={error ? "code-error" : undefined}
          busy={submitting}
          focusToken={focusToken}
        />
        <div className="flex flex-col gap-4">
          <Button fullWidth type="submit" aria-disabled={submitting}>
            {submitting ? CODE_SCREEN.submitting : submitLabel}
          </Button>
          <p className="text-content-brand type-body-m flex flex-wrap items-center justify-center gap-x-2.5 font-medium">
            <span>{CODE_SCREEN.resendPrefix}</span>
            <TextButton chevron="right" onClick={onResend} aria-disabled={resending}>
              {CODE_SCREEN.resend}
            </TextButton>
          </p>
          {status && <StatusMessage>{status}</StatusMessage>}
        </div>
      </div>
    </form>
  );
}
