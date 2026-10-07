interface MessagePreviewBoxProps {
  type: "sms" | "email";
  content: string;
  customerName?: string;
  subject?: string;
}

export function MessagePreviewBox({
  type,
  content,
  customerName,
  subject,
}: MessagePreviewBoxProps) {
  return (
    <div className="rounded-inner border-border bg-surface flex flex-col gap-3 border p-4">
      {/* Type badge */}
      <span className="text-text-secondary text-xs font-medium uppercase tracking-wide">
        {type === "sms" ? "SMS Preview" : "Email Preview"}
      </span>

      {type === "email" && subject && (
        <p className="text-text-primary text-sm font-semibold">{subject}</p>
      )}

      {customerName && <p className="text-text-secondary text-xs">To: {customerName}</p>}

      {/* Message bubble */}
      <div className="bg-surface-accent rounded-inner p-3">
        <p className="text-text-primary whitespace-pre-wrap text-sm">{content}</p>
      </div>
    </div>
  );
}
