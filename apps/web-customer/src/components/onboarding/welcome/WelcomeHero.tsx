import type { ReactNode } from "react";
import { PrimaryButton } from "../../common";

interface WelcomeHeroProps {
  practiceName: string;
  practiceLocation?: string;
  hasStarted?: boolean;
  onStart?: () => void;
}

export function WelcomeHero({
  practiceName,
  practiceLocation,
  hasStarted = false,
  onStart,
}: WelcomeHeroProps) {
  const headline = hasStarted ? `Welcome back, ${practiceName}` : `Welcome, ${practiceName}`;

  return (
    <section
      className={`bg-surface-header flex flex-col gap-16 px-[136px] py-[88px] ${hasStarted ? "" : "min-h-[880px]"}`}
    >
      <div className="flex items-start gap-8">
        {/* Left: welcome text */}
        <div className="flex-1">
          <h1 className="text-slate text-[48px] font-semibold leading-[70px]">{headline}</h1>
          <div className="bg-cta mt-2 h-2 w-8" />
          <p className="text-text-primary mt-4 text-xl font-normal">
            Your personalized onboarding experience is here. We've streamlined each step to help you
            get up and running quickly, with guidance along the way.
          </p>
        </div>

        {/* Right: McKesson team card */}
        <McKessonTeamCard practiceName={practiceName} practiceLocation={practiceLocation} />
      </div>

      {/* Stat blocks + CTA bar — hidden for returning user */}
      {!hasStarted && <HeroStatBlocks />}
      {!hasStarted && <StartOnboardingBar onStart={onStart} />}
    </section>
  );
}

const DEMO_TEAM = [
  { name: "Mike DeGarmo", role: "Dedicated Sales Contact" },
  { name: "Tiffany Ritz", role: "24/7 Onboarding Specialist" },
];

function getTwoWeekWorkdayDate(): string {
  const date = new Date();
  let workdays = 0;
  while (workdays < 10) {
    date.setDate(date.getDate() + 1);
    const day = date.getDay();
    if (day !== 0 && day !== 6) workdays++;
  }
  return date.toLocaleDateString("en-US", { month: "long", day: "numeric" });
}

const DEMO_GO_LIVE = getTwoWeekWorkdayDate();

interface McKessonTeamCardProps {
  practiceName: string;
  practiceLocation?: string;
}

function McKessonTeamCard({ practiceName, practiceLocation }: McKessonTeamCardProps) {
  return (
    <div className="bg-sidebar-gradient rounded-card border-border-light flex w-[570px] shrink-0 flex-col gap-6 border p-8">
      {/* Practice header */}
      <div className="flex items-center gap-4">
        <div className="bg-surface flex h-12 w-12 shrink-0 items-center justify-center rounded-full">
          <PracticeIcon />
        </div>
        <div className="flex flex-col gap-0.5">
          <span className="text-sidebar-text text-base font-semibold">{practiceName}</span>
          {practiceLocation && (
            <span className="text-sidebar-muted text-sm">{practiceLocation}</span>
          )}
        </div>
      </div>

      {/* Divider */}
      <div className="border-border-light/30 border-t" />

      {/* Team members */}
      <div className="flex flex-col gap-3">
        <span className="text-sidebar-muted text-xs font-semibold uppercase tracking-[0.12em]">
          Your McKesson team
        </span>
        <div className="flex gap-6">
          {DEMO_TEAM.map((member) => (
            <TeamMember key={member.name} name={member.name} role={member.role} />
          ))}
        </div>
      </div>

      {/* Divider */}
      <div className="border-border-light/30 border-t" />

      {/* Footer: go-live + action buttons */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <CalendarIcon />
          <span className="text-sidebar-text text-sm">
            Estimated Go-Live: <strong className="font-bold">{DEMO_GO_LIVE}</strong>
          </span>
        </div>
        <div className="flex gap-2">
          <ActionButton label="Chat" icon={<ChatIcon />} />
          <ActionButton label="Call" icon={<PhoneIconSm />} />
          <ActionButton label="Email" icon={<MailIcon />} />
        </div>
      </div>
    </div>
  );
}

function TeamMember({ name, role }: { name: string; role: string }) {
  const initials = name
    .split(" ")
    .map((n) => n[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  return (
    <div className="flex items-center gap-3">
      <div className="bg-surface flex h-10 w-10 shrink-0 items-center justify-center rounded-full">
        <span className="text-slate text-xs font-semibold">{initials}</span>
      </div>
      <div className="flex flex-col gap-0.5">
        <span className="text-sidebar-text text-sm font-semibold">{name}</span>
        <span className="text-sidebar-muted text-xs">{role}</span>
      </div>
    </div>
  );
}

function ActionButton({ label, icon }: { label: string; icon: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      className="border-border-light/40 hover:bg-sidebar-active-bg flex h-9 w-9 items-center justify-center rounded-lg border transition-colors"
    >
      {icon}
    </button>
  );
}

function HeroStatBlocks() {
  return (
    <div className="grid grid-cols-3 gap-6">
      <StatBlock
        icon={<StatClockIcon />}
        value="35 Minutes"
        label="Your time to complete"
        description="Complete onboarding at your own pace. We'll save your progress as you go."
      />
      <StatBlock
        icon={<StatCalendarIcon />}
        value="7-10 Days"
        label="McKesson processing time"
        description="Includes review and account setup. Track your progress anywhere, anytime."
      />
      <StatBlock
        icon={<StatPhoneIcon />}
        value="24/7 Support"
        label="Get in touch"
        description="Use your mobile device to get the answers you need, whenever you need them."
      />
    </div>
  );
}

interface StatBlockProps {
  icon: ReactNode;
  value: string;
  label: string;
  description: string;
}

function StatBlock({ icon, value, label, description }: StatBlockProps) {
  return (
    <div className="bg-surface border-border rounded-card flex flex-col gap-4 border p-6">
      <div className="flex items-center gap-4">
        <div className="bg-slate flex h-14 w-14 shrink-0 items-center justify-center rounded-[12px]">
          {icon}
        </div>
        <span className="text-slate text-2xl font-bold">{value}</span>
      </div>
      <div className="flex flex-col gap-1">
        <p className="text-slate text-base font-semibold">{label}</p>
        <p className="text-text-secondary text-sm">{description}</p>
      </div>
    </div>
  );
}

function StatClockIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="white"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <circle cx="12" cy="12" r="10" />
      <polyline points="12 6 12 12 16 14" />
    </svg>
  );
}

function StatCalendarIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="white"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
      <line x1="16" y1="2" x2="16" y2="6" />
      <line x1="8" y1="2" x2="8" y2="6" />
      <line x1="3" y1="10" x2="21" y2="10" />
    </svg>
  );
}

function StatPhoneIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="white"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="5" y="2" width="14" height="20" rx="2" ry="2" />
      <line x1="12" y1="18" x2="12.01" y2="18" />
    </svg>
  );
}

function StartOnboardingBar({ onStart }: { onStart?: () => void }) {
  return (
    <div className="bg-sidebar-gradient border-border-light/80 flex items-center justify-between rounded-[88px] border px-6 py-4">
      <div className="flex flex-col gap-0.5 pl-6">
        <span className="text-sidebar-text text-base font-semibold">Let's get started.</span>
        <span className="text-sidebar-text text-base">
          Complete your account setup in about 35 minutes.
        </span>
      </div>
      {/* Warm peach CTA variant per Figma — distinct from standard bg-cta */}
      <PrimaryButton
        onClick={onStart}
        disabled={!onStart}
        className="text-slate hover:bg-cta-warm-hover bg-cta-warm focus-visible:ring-slate shrink-0"
      >
        Start Onboarding
      </PrimaryButton>
    </div>
  );
}

function PracticeIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-slate shrink-0"
    >
      <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
      <polyline points="9 22 9 12 15 12 15 22" />
    </svg>
  );
}

function CalendarIcon() {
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
      <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
      <line x1="16" y1="2" x2="16" y2="6" />
      <line x1="8" y1="2" x2="8" y2="6" />
      <line x1="3" y1="10" x2="21" y2="10" />
    </svg>
  );
}

function ChatIcon() {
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
      className="text-border-light"
    >
      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
    </svg>
  );
}

function PhoneIconSm() {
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
      className="text-border-light"
    >
      <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07A19.5 19.5 0 0 1 4.69 12 19.79 19.79 0 0 1 1.63 3.4 2 2 0 0 1 3.6 1.22h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L7.91 8.82a16 16 0 0 0 6.29 6.29l.96-.96a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z" />
    </svg>
  );
}

function MailIcon() {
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
      className="text-border-light"
    >
      <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" />
      <polyline points="22,6 12,13 2,6" />
    </svg>
  );
}
