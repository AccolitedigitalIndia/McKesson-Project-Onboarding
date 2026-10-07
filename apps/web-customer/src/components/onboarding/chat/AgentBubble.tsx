type CtaOption = { label: string; responseText: string };

interface AgentBubbleProps {
  text?: string;
  ctaOptions?: CtaOption[];
  onCta?: (responseText: string) => void;
  ctaDisabled?: boolean;
  isLoading?: boolean;
}

function renderBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

export function AgentBubble({
  text,
  ctaOptions,
  onCta,
  ctaDisabled = false,
  isLoading = false,
}: AgentBubbleProps) {
  if (isLoading) {
    return (
      <div className="flex max-w-[85%] items-end gap-3">
        <MackAvatar />
        <div className="rounded-2xl rounded-bl-none bg-[#ECF5F8] px-4 py-3">
          <div className="flex items-center gap-1.5">
            {[0, 1, 2].map((i) => (
              <span
                key={i}
                className="bg-text-secondary h-2 w-2 animate-bounce rounded-full"
                style={{ animationDelay: `${i * 150}ms` }}
              />
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex max-w-[85%] flex-col gap-3">
      <div className="flex items-end gap-3">
        <MackAvatar />
        <div className="rounded-2xl rounded-bl-none bg-[#ECF5F8] px-4 py-3 text-sm leading-relaxed text-gray-800">
          {text && renderBold(text)}
        </div>
      </div>
      {ctaOptions && ctaOptions.length > 0 && (
        <div className="ml-10 flex flex-wrap gap-2">
          {ctaOptions.map((opt, i) =>
            i === 0 ? (
              <button
                key={opt.label}
                type="button"
                onClick={() => onCta?.(opt.responseText)}
                disabled={ctaDisabled}
                className="bg-cta hover:bg-cta-hover rounded-full px-5 py-2 text-sm font-semibold text-white transition-colors disabled:cursor-not-allowed disabled:opacity-50"
              >
                {opt.label}
              </button>
            ) : (
              <button
                key={opt.label}
                type="button"
                onClick={() => onCta?.(opt.responseText)}
                disabled={ctaDisabled}
                className="rounded-full border border-gray-300 bg-white px-5 py-2 text-sm font-semibold text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {opt.label}
              </button>
            ),
          )}
        </div>
      )}
    </div>
  );
}

function MackAvatar() {
  return (
    <div className="bg-cta flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white">
      M
    </div>
  );
}
