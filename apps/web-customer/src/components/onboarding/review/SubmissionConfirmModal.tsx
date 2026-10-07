import ReactDOM from "react-dom";

interface SubmissionConfirmModalProps {
  onGoToDashboard: () => void;
}

export function SubmissionConfirmModal({ onGoToDashboard }: SubmissionConfirmModalProps) {
  const nextSteps = buildNextSteps();

  const modal = (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="w-full max-w-sm rounded-2xl bg-white px-8 py-8 shadow-2xl">
        {/* Icon */}
        <div className="mb-6 flex justify-center">
          <div className="bg-slate flex h-16 w-16 items-center justify-center rounded-2xl">
            <ClipboardCheckIcon />
          </div>
        </div>

        {/* Heading */}
        <h2 className="text-slate mb-3 text-center text-xl font-bold leading-snug">
          Congratulations!
          <br />
          Your documents have been submitted.
        </h2>

        {/* Body */}
        <p className="text-text-secondary mb-6 text-center text-sm leading-relaxed">
          Sit back while our team completes the remaining setup. We'll let you know when it's time
          for next steps.
        </p>

        {/* Next Steps */}
        <div className="mb-6">
          <p className="text-slate mb-3 text-sm font-bold">Next Steps</p>
          <div className="flex flex-col divide-y divide-gray-100">
            {nextSteps.map((step) => (
              <div key={step.label} className="flex items-start gap-2 py-2.5">
                <span className="text-primary mt-0.5 text-xs">·</span>
                <p className="text-text-secondary text-sm">
                  {step.label} — Expected <span className="font-medium">{step.expectedDate}</span>
                </p>
              </div>
            ))}
          </div>
        </div>

        {/* CTA */}
        <button
          type="button"
          onClick={onGoToDashboard}
          className="bg-primary hover:bg-primary-hover w-full rounded-full py-3 text-sm font-semibold text-white transition-colors"
        >
          Go to Dashboard
        </button>
      </div>
    </div>
  );

  return ReactDOM.createPortal(modal, document.body);
}

function buildNextSteps() {
  const base = new Date();
  base.setDate(base.getDate() + 34);
  const fmt = (d: Date) =>
    d.toLocaleDateString("en-US", { month: "2-digit", day: "2-digit", year: "numeric" });

  const hin = new Date(base);
  const gpo = new Date(base);
  gpo.setDate(gpo.getDate() + 7);

  return [
    { label: "HIN number available", expectedDate: fmt(hin) },
    { label: "GPO signing available", expectedDate: fmt(gpo) },
  ];
}

function ClipboardCheckIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="28"
      height="28"
      viewBox="0 0 24 24"
      fill="none"
      stroke="white"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" />
      <rect x="9" y="3" width="6" height="4" rx="1" />
      <path d="M9 12l2 2 4-4" />
    </svg>
  );
}
