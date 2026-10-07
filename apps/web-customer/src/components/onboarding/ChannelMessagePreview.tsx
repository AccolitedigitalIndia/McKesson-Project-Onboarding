import { useEffect, useId, useRef, useState } from "react";
import type { SmsPreview, EmailPreview } from "../../utils/messageTemplates";

// PoC ONLY — the inline-edit affordance for recipient overrides exists so a
// presenter can redirect the demo email at send time without touching seed
// data. The interaction model is deliberately minimal: double-click the
// "To: …" line to enter edit mode, type the new value, then Enter/blur/Save
// to commit (Escape/Cancel to revert). No visible Edit button — the demo
// presenter is briefed on the gesture; tooltip + hover styling give a hint
// for anyone exploring. H1 would replace this entirely with a real recipient
// directory picker, server-side validation, and keyboard-accessible affordance.

interface ChannelRowProps {
  label: string;
  toAddress?: string;
  messageContent: string;
  enabled: boolean;
  onToggle: (enabled: boolean) => void;
  onSave?: (newValue: string) => void;
  inputType?: "text" | "email" | "tel";
}

function ChannelRow({
  label,
  toAddress,
  messageContent,
  enabled,
  onToggle,
  onSave,
  inputType = "text",
}: ChannelRowProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState(toAddress ?? "");
  const canEdit = Boolean(onSave);
  // Stable HTML-safe id for label/input pairing — `label` contains
  // spaces ("Send via Email") which is invalid in HTML id attributes.
  const inputId = useId();
  // Ref for pre-flight format validation in handleSave. Lets us defer
  // to the browser's built-in <input type="email"> rules instead of
  // hand-rolling a regex.
  const inputRef = useRef<HTMLInputElement>(null);

  // Keep the local draft in sync with the parent-provided toAddress
  // when the user isn't actively editing. Without this, a parent
  // re-render that regenerates emailPreview.to (e.g. tone selector
  // change) leaves draft stuck on the value at mount time and the
  // next edit would silently overwrite the fresh value with stale
  // content. While isEditing is true we deliberately do NOT sync —
  // the user's in-progress typing must win.
  useEffect(() => {
    if (!isEditing) setDraft(toAddress ?? "");
  }, [toAddress, isEditing]);

  function enterEditMode() {
    if (!canEdit) return;
    setDraft(toAddress ?? "");
    setIsEditing(true);
  }

  function handleChange(e: React.ChangeEvent<HTMLInputElement>) {
    setDraft(e.target.value);
  }

  function handleSave() {
    const value = draft.trim();
    // Pre-flight format validation — defer to the browser's built-in
    // <input type=...> rules via checkValidity. The backend's Pydantic
    // EmailStr would 422 a bad email anyway, but rejecting it here
    // means the user gets immediate feedback (display reverts to the
    // last valid toAddress) instead of a confusing post-submit error.
    // An empty value is allowed: it clears the override, falling the
    // recipient back to the seeded contact. Only invalid-when-non-empty
    // is the reject case.
    if (value && inputRef.current && !inputRef.current.checkValidity()) {
      setIsEditing(false);
      return;
    }
    onSave?.(value);
    setIsEditing(false);
  }

  function handleCancel() {
    setDraft(toAddress ?? "");
    setIsEditing(false);
  }

  function handleBlur(e: React.FocusEvent<HTMLInputElement>) {
    // Skip auto-save only when focus moves to Cancel — otherwise the
    // blur commits and Cancel has nothing to revert. Tabbing to or
    // clicking Save both fall through to handleSave; the follow-up
    // click on Save lands on a detached node (React unmounts the
    // button on re-render) so onSave still fires exactly once.
    const next = e.relatedTarget as HTMLElement | null;
    if (next?.dataset.editAction === "cancel") {
      return;
    }
    handleSave();
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      handleSave();
    } else if (e.key === "Escape") {
      e.preventDefault();
      handleCancel();
    }
  }

  return (
    <div className="flex items-start gap-2.5 py-2">
      {/* Checkbox */}
      <button
        type="button"
        role="checkbox"
        aria-checked={enabled}
        aria-label={`Toggle ${label}`}
        onClick={() => onToggle(!enabled)}
        className="mt-0.5 flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-[4px] border"
        style={{
          backgroundColor: "#ecf5f8",
          borderColor: "#d0d6de",
        }}
      >
        {enabled && (
          <svg aria-hidden="true" viewBox="0 0 12 12" fill="none" className="h-3 w-3">
            <path
              d="M2 6l3 3 5-5"
              stroke="#00a99b"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        )}
      </button>

      {/* Content column */}
      <div className="flex flex-1 flex-col gap-2.5">
        {/* Title */}
        <div className="flex items-center justify-between">
          <span className="text-sm font-semibold text-[#333333]">{label}</span>
        </div>

        {/* To address — display or edit mode */}
        {isEditing ? (
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-[#333333]" htmlFor={inputId}>
              To:
            </label>
            <input
              id={inputId}
              ref={inputRef}
              type={inputType}
              value={draft}
              onChange={handleChange}
              onBlur={handleBlur}
              onKeyDown={handleKeyDown}
              className="flex-1 rounded border border-[#d0d6de] px-2 py-1 text-xs"
              autoFocus
            />
            <button
              type="button"
              onClick={handleSave}
              aria-label={`Save recipient (${label})`}
              className="text-primary text-xs font-semibold underline"
            >
              Save
            </button>
            <button
              type="button"
              onClick={handleCancel}
              data-edit-action="cancel"
              aria-label={`Cancel editing recipient (${label})`}
              className="text-xs font-semibold text-[#666666] underline"
            >
              Cancel
            </button>
          </div>
        ) : (
          toAddress &&
          (canEdit ? (
            // Presentational element: AT shouldn't announce this as a
            // button (we don't expose a keyboard activation path in the
            // PoC). The cursor + tooltip give the gesture a visual hint
            // for mouse users.
            <span
              onDoubleClick={enterEditMode}
              title="Double-click to edit"
              className="cursor-text text-xs text-[#333333]"
            >
              To: {toAddress}
            </span>
          ) : (
            <span className="text-xs text-[#333333]">To: {toAddress}</span>
          ))
        )}

        {/* Message bubble — never use dangerouslySetInnerHTML here; content interpolates user-supplied customerName */}
        <div className="bg-primary-light p-5" style={{ borderRadius: "20px" }}>
          <p className="text-slate whitespace-pre-wrap text-sm leading-[21px]">{messageContent}</p>
        </div>
      </div>
    </div>
  );
}

interface ChannelMessagePreviewProps {
  smsPreview: SmsPreview;
  emailPreview: EmailPreview;
  smsEnabled: boolean;
  emailEnabled: boolean;
  onToggleSms: (enabled: boolean) => void;
  onToggleEmail: (enabled: boolean) => void;
  onSaveSms?: (phone: string) => void;
  onSaveEmail?: (email: string) => void;
}

export function ChannelMessagePreview({
  smsPreview,
  emailPreview,
  smsEnabled,
  emailEnabled,
  onToggleSms,
  onToggleEmail,
  onSaveSms,
  onSaveEmail,
}: ChannelMessagePreviewProps) {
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
        <span className="text-slate text-base font-semibold">Channel &amp; Message Preview</span>
      </div>

      {/* Channels */}
      <div className="flex flex-col px-4 pb-6">
        <ChannelRow
          label="Send via SMS"
          toAddress={smsPreview.to}
          messageContent={smsPreview.content}
          enabled={smsEnabled}
          onToggle={onToggleSms}
          onSave={onSaveSms}
          inputType="tel"
        />

        <div className="h-px w-full" style={{ background: "#b6e2fa" }} />

        <ChannelRow
          label="Send via Email"
          toAddress={emailPreview.to}
          messageContent={emailPreview.content}
          enabled={emailEnabled}
          onToggle={onToggleEmail}
          onSave={onSaveEmail}
          inputType="email"
        />
      </div>
    </div>
  );
}
