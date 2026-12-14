import { useEffect, useRef, useState } from "react";
import { SESSION_WARNING } from "../../content/staffCopy";
import { Alert, Button, Modal, TextButton } from "@mckesson/ui";

interface Props {
  secondsLeft: number;
  // Resolves false if the session could not be extended.
  onStay: () => Promise<boolean>;
  onSignOut: () => void;
}

// Figma writes the countdown as m:ss ("4:47").
function mss(total: number): string {
  const s = Math.max(0, Math.floor(total));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// What screen readers hear: rounded, and only updated at a few points so the
// countdown does not announce every second.
function spokenTime(seconds: number): string {
  if (seconds > 90) return `about ${Math.round(seconds / 60)} minutes remaining`;
  if (seconds > 15) return `about ${Math.round(seconds / 15) * 15} seconds remaining`;
  return "less than 15 seconds remaining";
}

// 1.9a (Figma 2399:4878), the same as web-customer's: the design system's
// Modal over the current page. Modal makes the rest of the page inert, keeps
// focus inside and restores it when it closes. Escape = stay.
export function SessionTimeoutWarning({ secondsLeft, onStay, onSignOut }: Props) {
  const stayRef = useRef<HTMLButtonElement>(null);
  const [failed, setFailed] = useState(false);
  const [spoken, setSpoken] = useState(() => spokenTime(secondsLeft));

  // Re-announce at a coarse schedule: every 30 seconds, and at 10 seconds.
  useEffect(() => {
    if (secondsLeft % 30 === 0 || secondsLeft === 10) setSpoken(spokenTime(secondsLeft));
  }, [secondsLeft]);

  async function stay() {
    setFailed(false);
    if (!(await onStay())) setFailed(true);
  }

  return (
    <Modal
      open
      // Escape keeps the session, it does not just hide the warning.
      onClose={() => void stay()}
      title={SESSION_WARNING.title}
      description={`${SESSION_WARNING.body} ${SESSION_WARNING.unsaved}`}
      initialFocusRef={stayRef}
    >
      <div className="flex flex-col items-center gap-2">
        <p aria-hidden="true" className="type-h1 text-(--modal-title) tabular-nums">
          {mss(secondsLeft)}
        </p>
        <p aria-hidden="true" className="type-body-xl">
          {SESSION_WARNING.remaining}
        </p>
        <p role="status" className="sr-only">
          {spoken}
        </p>
      </div>
      {failed && (
        <div className="w-full text-left">
          <Alert>{SESSION_WARNING.failed}</Alert>
        </div>
      )}
      <div className="flex w-full flex-col items-center gap-4">
        <Button fullWidth ref={stayRef} onClick={() => void stay()}>
          {SESSION_WARNING.stay}
        </Button>
        <TextButton chevron="right" onClick={onSignOut}>
          {SESSION_WARNING.signOut}
        </TextButton>
      </div>
    </Modal>
  );
}
