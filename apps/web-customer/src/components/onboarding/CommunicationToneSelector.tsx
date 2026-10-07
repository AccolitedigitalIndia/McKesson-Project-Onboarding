import type { MessageTone } from "../../utils/messageTemplates";

interface ToneOption {
  value: MessageTone;
  label: string;
  description: string;
}

const TONE_OPTIONS: ToneOption[] = [
  {
    value: "professional",
    label: "Business Professional",
    description:
      "Formal, documentation-focused communication. Emphasizes compliance, processes, and detailed requirements.",
  },
  {
    value: "energetic",
    label: "Energetic, Engaging",
    description:
      "Energetic, partnership-focused language. Emphasizes excitement, collaboration, and mutual success.",
  },
];

interface CommunicationToneSelectorProps {
  value: MessageTone;
  onChange: (tone: MessageTone) => void;
  aiSuggestedTone?: MessageTone;
}

export function CommunicationToneSelector({
  value,
  onChange,
  aiSuggestedTone,
}: CommunicationToneSelectorProps) {
  return (
    <div
      className="border-border bg-surface overflow-hidden border"
      style={{ borderRadius: "20px", borderWidth: "0.5px" }}
    >
      {/* Card header */}
      <div
        className="px-5 py-3"
        style={{
          background: "linear-gradient(190deg, #ffffff 0%, #ecf5f8 35%)",
        }}
      >
        <span className="text-slate text-base font-semibold">Communication Tone</span>
      </div>

      {/* Options */}
      <div className="flex flex-col gap-0 px-4 pb-6">
        {TONE_OPTIONS.map((option, index) => (
          <div key={option.value}>
            {index > 0 && <div className="h-px w-full" style={{ background: "#b6e2fa" }} />}
            <button
              type="button"
              onClick={() => onChange(option.value)}
              className="flex w-full cursor-pointer items-start gap-2.5 py-2 text-left"
            >
              {/* Radio */}
              <div
                className="mt-0.5 flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border"
                style={{
                  borderColor: value === option.value ? "#007bc7" : "#d0d6de",
                  backgroundColor: value === option.value ? "#ecf5f8" : "#ffffff",
                }}
              >
                {value === option.value && (
                  <div
                    className="h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: "#007bc7" }}
                  />
                )}
              </div>

              {/* Label + description */}
              <div className="flex flex-col gap-1.5">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-[#333333]">{option.label}</span>
                  {aiSuggestedTone === option.value && (
                    <span
                      className="bg-page-bg text-slate px-2.5 py-0.5 text-[10px] font-medium"
                      style={{
                        border: "0.5px solid #ff9a24",
                        borderRadius: "54px",
                      }}
                    >
                      AI Suggestion
                    </span>
                  )}
                </div>
                <span className="text-slate text-sm leading-[21px]">{option.description}</span>
              </div>
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
