export function SupportSection() {
  return (
    <section className="px-[136px] py-[80px]">
      <div className="bg-slate rounded-card flex min-h-[400px] items-center overflow-hidden">
        {/* Left: placeholder image area */}
        <div className="bg-sidebar-gradient relative flex h-full min-h-[400px] w-[55%] shrink-0 items-center justify-center">
          <SupportIllustration />
        </div>

        {/* Right: support copy */}
        <div className="flex flex-col gap-6 px-12 py-10">
          <div>
            <h2 className="text-sidebar-text text-3xl font-semibold leading-snug">
              You're not doing this alone.
            </h2>
            <div className="bg-cta mt-2 h-1.5 w-6" />
          </div>
          <p className="text-sidebar-muted text-lg leading-relaxed">
            Your dedicated McKesson onboarding specialist is available throughout every step.
            Questions, document help, status updates — we're here.
          </p>
          <div className="flex flex-col gap-3">
            <SupportFeature label="Live chat and email support" />
            <SupportFeature label="Document review assistance" />
            <SupportFeature label="Real-time status notifications" />
          </div>
        </div>
      </div>
    </section>
  );
}

function SupportFeature({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3">
      <div className="bg-cta flex h-5 w-5 shrink-0 items-center justify-center rounded-full">
        <svg
          aria-hidden="true"
          focusable="false"
          width="10"
          height="10"
          viewBox="0 0 12 12"
          fill="none"
          stroke="white"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <polyline points="2 6 5 9 10 3" />
        </svg>
      </div>
      <span className="text-sidebar-text text-sm">{label}</span>
    </div>
  );
}

function SupportIllustration() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="160"
      height="160"
      viewBox="0 0 160 160"
      fill="none"
      className="opacity-30"
    >
      {/* Headset silhouette */}
      <circle cx="80" cy="60" r="28" stroke="white" strokeWidth="4" />
      <path
        d="M52 60 C52 40 108 40 108 60"
        stroke="white"
        strokeWidth="4"
        fill="none"
        strokeLinecap="round"
      />
      <rect x="44" y="60" width="14" height="22" rx="7" fill="white" />
      <rect x="102" y="60" width="14" height="22" rx="7" fill="white" />
      <path
        d="M108 80 C108 90 94 96 80 96"
        stroke="white"
        strokeWidth="4"
        fill="none"
        strokeLinecap="round"
      />
      <path
        d="M80 96 L80 104 M72 104 L88 104"
        stroke="white"
        strokeWidth="4"
        strokeLinecap="round"
      />
      {/* Torso */}
      <path
        d="M56 128 C56 108 104 108 104 128"
        stroke="white"
        strokeWidth="4"
        fill="none"
        strokeLinecap="round"
      />
    </svg>
  );
}
