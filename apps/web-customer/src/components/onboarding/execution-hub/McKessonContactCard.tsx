interface McKessonContactCardProps {
  repName?: string;
  repTitle?: string;
  repEmail?: string;
  repPhone?: string;
}

export function McKessonContactCard({
  repName,
  repTitle,
  repEmail,
  repPhone,
}: McKessonContactCardProps) {
  const trimmedName = repName?.trim();
  const trimmedEmail = repEmail?.trim();
  const validEmail =
    trimmedEmail && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail) ? trimmedEmail : undefined;
  const trimmedPhone = repPhone?.trim();
  const validPhone = trimmedPhone && /[0-9]/.test(trimmedPhone) ? trimmedPhone : undefined;
  const initials = trimmedName
    ? trimmedName
        .split(" ")
        .filter(Boolean)
        .map((n) => n[0])
        .join("")
        .slice(0, 2)
        .toUpperCase()
    : "MC";

  return (
    <div className="bg-sidebar-gradient border-border-light rounded-card flex flex-col gap-6 border p-8">
      {/* Rep info */}
      <div className="flex items-center gap-4">
        <div className="bg-surface flex h-14 w-14 shrink-0 items-center justify-center rounded-full">
          <span className="text-slate text-sm font-semibold">{initials}</span>
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-sidebar-text text-base font-semibold">
            {repName ?? "Your McKesson Representative"}
          </span>
          <span className="text-sidebar-muted text-sm">{repTitle ?? "Onboarding Specialist"}</span>
        </div>
      </div>

      {/* Divider */}
      <div className="border-border-light/30 border-t" />

      {/* Contact details */}
      <div className="flex flex-col gap-3">
        {validEmail && (
          <div className="flex items-center gap-3">
            <EmailIcon />
            <a href={`mailto:${validEmail}`} className="text-sidebar-text text-sm hover:underline">
              {validEmail}
            </a>
          </div>
        )}
        {validPhone && (
          <div className="flex items-center gap-3">
            <PhoneIcon />
            <a
              href={`tel:${validPhone.replace(/[^0-9+]/g, "")}`}
              className="text-sidebar-text text-sm hover:underline"
            >
              {validPhone}
            </a>
          </div>
        )}
        {!validEmail && !validPhone && (
          <span className="text-sidebar-muted text-sm">
            Contact details will be provided shortly.
          </span>
        )}
      </div>
    </div>
  );
}

function EmailIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-border-light shrink-0"
    >
      <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" />
      <polyline points="22,6 12,13 2,6" />
    </svg>
  );
}

function PhoneIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-border-light shrink-0"
    >
      <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07A19.5 19.5 0 0 1 4.69 13 19.79 19.79 0 0 1 1.61 4.41 2 2 0 0 1 3.6 2.22h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L7.91 9.91a16 16 0 0 0 6.18 6.18l.91-.91a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z" />
    </svg>
  );
}
