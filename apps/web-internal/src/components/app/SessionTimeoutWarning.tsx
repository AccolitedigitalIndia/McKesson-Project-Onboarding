import { useEffect, useRef, useState } from "react";
import { SESSION_WARNING } from "../../content/staffCopy";
import { Button, TextButton } from "./ui";

interface Props {
  secondsLeft: number;
  // Resolves false if the session could not be extended.
  onStay: () => Promise<boolean>;
  onSignOut: () => void;
}

function mmss(total: number): string {
  const s = Math.max(0, Math.floor(total));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

// What screen readers hear: rounded, and only updated at a few points so the
// countdown does not announce every second.
function spokenTime(seconds: number): string {
  if (seconds > 90) return `about ${Math.round(seconds / 60)} minutes remaining`;
  if (seconds > 15) return `about ${Math.round(seconds / 15) * 15} seconds remaining`;
  return "less than 15 seconds remaining";
}

// Same component as web-customer's (no shared UI package yet).
// 1.9a: a native modal <dialog> over the current page. showModal() makes the
// rest of the page inert (no clicks, no screen-reader browsing behind it),
// keeps focus inside, and restores focus when it closes. Escape = stay.
export function SessionTimeoutWarning({ secondsLeft, onStay, onSignOut }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const stayRef = useRef<HTMLButtonElement>(null);
  const [failed, setFailed] = useState(false);
  const [spoken, setSpoken] = useState(() => spokenTime(secondsLeft));

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) {
      // Fallback for environments without showModal(): open it non-modally.
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    }
    stayRef.current?.focus();
    return () => {
      if (!dialog?.open) return;
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    };
  }, []);

  // Re-announce at a coarse schedule: every 30 seconds, and at 10 seconds.
  useEffect(() => {
    if (secondsLeft % 30 === 0 || secondsLeft === 10) setSpoken(spokenTime(secondsLeft));
  }, [secondsLeft]);

  async function stay() {
    setFailed(false);
    if (!(await onStay())) setFailed(true);
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="session-warning-title"
      aria-describedby="session-warning-body"
      onCancel={(e) => {
        e.preventDefault(); // Escape keeps the session, it does not just hide the warning
        void stay();
      }}
      className="text-slate m-auto w-[calc(100%-2rem)] max-w-[440px] rounded-[40px] bg-white px-6 py-11 text-center backdrop:bg-black/30 sm:px-11"
    >
      <div className="flex flex-col items-center gap-5">
        <h2 id="session-warning-title" className="text-2xl font-medium leading-8">
          {SESSION_WARNING.title}
        </h2>
        <p id="session-warning-body" className="text-slate-80 text-sm leading-6">
          {SESSION_WARNING.body}
        </p>
        <div className="flex flex-col items-center gap-1">
          <p aria-hidden="true" className="text-[40px] font-semibold tabular-nums leading-[44px]">
            {mmss(secondsLeft)}
          </p>
          <p aria-hidden="true" className="text-text-legal text-xs">
            {SESSION_WARNING.remaining}
          </p>
          <p role="status" className="sr-only">
            {spoken}
          </p>
        </div>
        <p className="text-text-legal text-sm">{SESSION_WARNING.unsaved}</p>
        {failed && (
          <p
            role="alert"
            className="bg-error-bg text-error-text w-full rounded-lg px-3 py-2 text-sm"
          >
            {SESSION_WARNING.failed}
          </p>
        )}
        <Button ref={stayRef} onClick={() => void stay()}>
          {SESSION_WARNING.stay}
        </Button>
        <TextButton onClick={onSignOut}>{SESSION_WARNING.signOut}</TextButton>
      </div>
    </dialog>
  );
}
