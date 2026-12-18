// Small shared pieces for the playground. Everything here is built from design-system tokens
// and @onboard/ui components; nothing introduces a new UI kit.

import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type ButtonHTMLAttributes,
  type ReactNode,
  type SVGProps,
} from "react";
import { Button, CheckIcon, Modal, WarningIcon } from "@onboard/ui";
import { CUSTOMER } from "../data/journey";
import type { CustomerStatus } from "../types";

export const cx = (...c: Array<string | false | null | undefined>) => c.filter(Boolean).join(" ");

export const FOCUS =
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-(--focus-ring-offset) focus-visible:outline-(--link-focus-ring)";

// ── Icons (24px grid, stroke) ────────────────────────────────────────────────

function Svg(props: SVGProps<SVGSVGElement> & { size?: number }) {
  const { size = 20, children, ...rest } = props;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  );
}
type IconP = { size?: number; className?: string };
export const HelpGlyph = (p: IconP) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="10" />
    <path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3" />
    <path d="M12 17h.01" />
  </Svg>
);
export const PencilGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
  </Svg>
);
export const MailGlyph = (p: IconP) => (
  <Svg {...p}>
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <path d="m3 7 9 6 9-6" />
  </Svg>
);
export const PhoneGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z" />
  </Svg>
);
export const ChatGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
  </Svg>
);
export const CalendarGlyph = (p: IconP) => (
  <Svg {...p}>
    <rect x="3" y="4" width="18" height="18" rx="2" />
    <path d="M16 2v4M8 2v4M3 10h18" />
  </Svg>
);
export const ClockGlyph = (p: IconP) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="10" />
    <path d="M12 6v6l4 2" />
  </Svg>
);
export const UploadGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
    <path d="m17 8-5-5-5 5M12 3v12" />
  </Svg>
);
export const DocGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <path d="M14 2v6h6M9 13h6M9 17h6" />
  </Svg>
);
export const CloseGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="M18 6 6 18M6 6l12 12" />
  </Svg>
);
export const ChevronLeftGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="m15 18-6-6 6-6" />
  </Svg>
);
export const ChevronRightGlyph = (p: IconP) => (
  <Svg {...p}>
    <path d="m9 18 6-6-6-6" />
  </Svg>
);

// ── Layout atoms ─────────────────────────────────────────────────────────────

export function Panel({
  children,
  className,
  tone = "default",
  ...rest
}: {
  children: ReactNode;
  className?: string;
  tone?: "default" | "subtle" | "navy";
} & React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      {...rest}
      className={cx(
        "rounded-3xl p-5 sm:p-6",
        tone === "default" && "border-border-default bg-surface-default border",
        tone === "subtle" && "bg-surface-subtle",
        tone === "navy" && "bg-gradient-navy text-white",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function SectionTitle({ children, id }: { children: ReactNode; id?: string }) {
  return (
    <h2 id={id} className="type-h5 text-content-brand">
      {children}
    </h2>
  );
}

export function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="type-eyebrow-s text-content-muted">{children}</p>;
}

/** Heading with the design system's short orange rule under it. */
export function PageHeading({ children, level = 1 }: { children: ReactNode; level?: 1 | 2 }) {
  const H = level === 1 ? "h1" : "h2";
  return (
    <div className="flex flex-col gap-2">
      <H className={cx(level === 1 ? "type-h3" : "type-h4", "text-content-brand")}>{children}</H>
    </div>
  );
}

const CHIP: Record<CustomerStatus, string> = {
  "Not started": "bg-mck-gray-10 text-mck-gray-80",
  "In progress": "bg-mck-blue-20 text-mck-navy-100",
  "Waiting on you": "bg-mck-orange-20 text-mck-navy-100",
  "Waiting on McKesson": "bg-mck-navy-10 text-mck-navy-100",
  Done: "bg-mck-teal-20 text-mck-navy-100",
};

/** One of the five statuses a customer ever sees. Text always carries the meaning. */
export function StatusChip({ status }: { status: CustomerStatus }) {
  return (
    <span
      className={cx(
        "type-body-s inline-flex min-h-7 shrink-0 items-center gap-1 rounded-full px-3 py-1 font-medium",
        CHIP[status],
      )}
    >
      {status === "Done" && <CheckIcon size={14} />}
      {status === "Waiting on you" && <WarningIcon size={14} />}
      {status}
    </span>
  );
}

/** A text-style action that still has a 44px touch target. */
export function LinkButton({
  children,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...rest}
      className={cx(
        "type-body-m text-content-link inline-flex min-h-11 min-w-11 cursor-pointer items-center justify-center gap-1 rounded-full px-3 font-medium underline-offset-4 hover:underline",
        FOCUS,
        className,
      )}
    >
      {children}
    </button>
  );
}

/** A persistent back link, placed above the page heading (GOV.UK / NHS back-link pattern). */
export function BackLink({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <LinkButton onClick={onClick} className="-ml-3 self-start">
      <Svg size={18}>
        <path d="m15 18-6-6 6-6" />
      </Svg>
      {label}
    </LinkButton>
  );
}

/** The one line of subcopy under a page title. Every page uses this, in the same place. */
export function PageIntro({ children }: { children: ReactNode }) {
  return <p className="type-body-l text-mck-navy-80 max-w-2xl">{children}</p>;
}

export function Avatar({
  initials,
  className,
  size = 44,
}: {
  initials: string;
  className: string;
  size?: number;
}) {
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.36) }}
      className={cx(
        "flex shrink-0 items-center justify-center rounded-full font-semibold",
        className,
      )}
    >
      {initials}
    </span>
  );
}

// ── Help tooltip (level 1) ───────────────────────────────────────────────────

export function HelpTip({ text, label }: { text: string; label: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <span
      className="relative inline-flex shrink-0"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        aria-label={`Quick help: ${label}`}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open) {
            e.stopPropagation();
            setOpen(false);
          }
        }}
        className={cx(
          "text-content-link hover:bg-surface-subtle flex size-11 cursor-pointer items-center justify-center rounded-full",
          FOCUS,
        )}
      >
        <HelpGlyph size={20} />
      </button>
      {open && (
        <span
          role="tooltip"
          id={id}
          className="type-body-s bg-surface-inverse absolute right-0 top-11 z-20 w-64 max-w-[calc(100vw-3rem)] rounded-xl px-4 py-3 text-white shadow-lg"
        >
          {text}
        </span>
      )}
    </span>
  );
}

// ── Side panel (native dialog: focus trap, Escape and focus return built in) ─

export function SidePanel({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="bg-surface-default border-border-default fixed inset-y-0 left-auto right-0 m-0 h-dvh max-h-dvh w-full max-w-md overflow-y-auto border-l p-0 shadow-[-8px_0_24px_rgba(20,51,89,0.12)] backdrop:bg-[rgba(20,51,89,0.35)]"
    >
      {open && (
        <div className="flex min-h-full flex-col gap-5 p-5 sm:p-6">
          <div className="flex items-center justify-between gap-3">
            <h2 id={titleId} className="type-h5 text-content-brand">
              {title}
            </h2>
            <button
              type="button"
              aria-label={`Close ${title}`}
              onClick={onClose}
              className={cx(
                "text-content-brand bg-surface-subtle flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full",
                FOCUS,
              )}
            >
              <CloseGlyph />
            </button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}

// ── Viewport ─────────────────────────────────────────────────────────────────

export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(query);
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

// ── Portal-wide help: specialist modal ─────────────────

interface PortalUiApi {
  openSpecialist: () => void;
  /** Ask to save and leave (opens the confirm). */
  requestExit: () => void;
}
export const PortalUiContext = createContext<PortalUiApi>({
  openSpecialist: () => undefined,
  requestExit: () => undefined,
});
export const usePortalUi = () => useContext(PortalUiContext);

export function SpecialistModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [sent, setSent] = useState<string | null>(null);
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) setSent(null);
  }, [open]);
  const { name, role } = CUSTOMER.specialist;
  return (
    <Modal
      open={open}
      onClose={onClose}
      align="start"
      title={`Talk to ${name}`}
      description={`${name} is your ${role}. Choose how you would like to be reached.`}
      initialFocusRef={first}
      closeOnBackdropClick
    >
      <div className="flex flex-col gap-3">
        {(["message", "call", "email"] as const).map((c, i) => (
          <Button
            key={c}
            ref={i === 0 ? first : undefined}
            variant="secondary"
            fullWidth
            onClick={() => setSent(c)}
          >
            {c === "message" ? "Message me" : c === "call" ? "Call me" : "Email me"}
          </Button>
        ))}
        <p role="status" className="type-body-m text-content-brand min-h-6">
          {sent &&
            `Done. ${name} will reach out by ${sent === "message" ? "message" : sent} shortly.`}
        </p>
        <Button fullWidth onClick={onClose}>
          Close
        </Button>
      </div>
    </Modal>
  );
}

/**
 * Short visible copy above a text field, tied to it. Nielsen Norman Group: keep the words that
 * describe the field outside the box, where they stay visible while someone types.
 */
export function FieldHint({ htmlFor, children }: { htmlFor: string; children?: string }) {
  if (!children) return null;
  return (
    <label htmlFor={htmlFor} className="type-body-s text-content-muted mb-1.5 block">
      {children}
    </label>
  );
}

/** A text field with its label above it, outside the box, like every other field. */
export function TopLabel({
  id,
  label,
  children,
}: {
  id: string;
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="w-full min-w-0">
      <FieldHint htmlFor={id}>{label}</FieldHint>
      {children}
    </div>
  );
}
