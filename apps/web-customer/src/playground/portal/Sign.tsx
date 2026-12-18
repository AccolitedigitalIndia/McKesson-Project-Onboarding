// Review and sign. Documents are bundled, each with a one-line summary before the full text.
// The full text has to be read (scrolled to the end) before signing. Works on a phone.

import { useEffect, useRef, useState } from "react";
import { Alert, Button, CheckIcon, TextField } from "@onboard/ui";
import { fullText, signDocsFor } from "../data/journey";
import { groupSigned, groupSignedCount, isSigned } from "../derive";
import { usePlayground } from "../state";
import type { SignDoc, SignGroup } from "../types";
import {
  cx,
  DocGlyph,
  FOCUS,
  LinkButton,
  PageHeading,
  Panel,
  SectionTitle,
  TopLabel,
} from "../ui/common";

const GROUP_TITLE: Record<SignGroup, string> = {
  credit: "Credit agreements",
  gpo: "GPO packet",
  mfr: "Manufacturer forms",
};

export function SignedCopies({ group }: { group?: SignGroup }) {
  const { s } = usePlayground();
  const groups: SignGroup[] = group ? [group] : ["credit", "gpo", "mfr"];
  const rows = groups.flatMap((g) => signDocsFor(g, s.answers).filter((d) => isSigned(s, d.id, g)));
  function download(d: SignDoc) {
    const rec = s.signed[d.id];
    const blob = new Blob(
      [`${d.title}\nSigned by ${rec.name} on ${rec.at}\n\n${fullText(d).join("\n\n")}`],
      { type: "text/plain" },
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${d.id}-signed.txt`;
    a.click();
    URL.revokeObjectURL(url);
  }
  return (
    <Panel>
      <SectionTitle>Signed copies we are keeping</SectionTitle>
      {rows.length === 0 ? (
        <p className="type-body-m text-mck-navy-80 mt-2">
          Nothing signed yet. Signed copies will be listed here.
        </p>
      ) : (
        <ul className="mt-2 flex flex-col">
          {rows.map((d) => (
            <li
              key={d.id}
              className="border-border-default flex flex-wrap items-center justify-between gap-2 border-b py-1 last:border-b-0"
            >
              <span className="type-body-m text-content-brand flex items-center gap-2">
                <DocGlyph /> {d.title}
                <span className="type-body-s text-content-muted">
                  · {s.signed[d.id].name}, {s.signed[d.id].at}
                </span>
              </span>
              <LinkButton onClick={() => download(d)}>
                Download<span className="sr-only"> {d.title}</span>
              </LinkButton>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function Sign({
  group,
  docId,
  embedded,
}: {
  group: SignGroup;
  /** Show only this form (used inside the wizard, one form per step). */
  docId?: string;
  embedded?: boolean;
}) {
  const { s, sign, go, persona, role } = usePlayground();
  const docs = signDocsFor(group, s.answers);
  const firstOpen = docs.findIndex((d) => !isSigned(s, d.id, group) && !d.optional);
  const pinned = docId ? docs.findIndex((d) => d.id === docId) : -1;
  const [idx0, setIdx] = useState(Math.max(0, firstOpen));
  const idx = pinned >= 0 ? pinned : idx0;
  const [read, setRead] = useState<Record<string, boolean>>({});
  const [name, setName] = useState("");
  const [agree, setAgree] = useState(false);
  const [msg, setMsg] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const doc = docs[Math.min(idx, docs.length - 1)];
  const preparer = s.contacts.find((c) => c.id === s.assignments.finance);

  useEffect(() => {
    if (pinned >= 0) return;
    setIdx(
      Math.max(
        0,
        docs.findIndex((d) => !isSigned(s, d.id, group) && !d.optional),
      ),
    );
    // Only when the group changes: the reviewer flipped role or scenario.
  }, [group, role]);

  useEffect(() => {
    setAgree(false);
    const el = box.current;
    if (!el) return;
    el.scrollTop = 0;
    if (el.scrollHeight <= el.clientHeight + 4 && doc) setRead((r) => ({ ...r, [doc.id]: true }));
  }, [doc?.id]);

  if (group === "gpo" && !s.scenarios.accountReady) {
    return (
      <div className="flex flex-col gap-6">
        {!embedded && <PageHeading>GPO packet</PageHeading>}
        <Alert type="info" title="Waiting on McKesson">
          We will open your GPO forms as soon as your account number and HIN exist. We will tell you
          the moment they are ready.
        </Alert>
      </div>
    );
  }
  if (!doc) return <p className="type-body-m">No documents to sign here.</p>;

  const signed = isSigned(s, doc.id, group);
  const allDone = groupSigned(s, group);
  const [signedN, signedTotal] = groupSignedCount(s, group);
  const canSign = Boolean(read[doc.id]) && agree && name.trim().length >= 3;
  const version = s.scenarios.envelopeResent ? 2 : 1;

  function onScroll() {
    const el = box.current;
    if (el && el.scrollTop + el.clientHeight >= el.scrollHeight - 8)
      setRead((r) => ({ ...r, [doc.id]: true }));
  }

  function doSign() {
    if (!canSign) return;
    sign([doc.id], name.trim(), version);
    setMsg(`${doc.title} signed.`);
    setAgree(false);
    const nextIdx = docs.findIndex((d, i) => i > idx && !isSigned(s, d.id, group));
    if (nextIdx >= 0 && pinned < 0) setIdx(nextIdx);
  }

  const resentNote =
    group === "gpo"
      ? "The GPO changed a form version, so your earlier signature expired. Please review and sign again."
      : "McKesson sent a new version of these agreements. Your earlier signature was voided, so please review and sign again.";

  return (
    <div className="flex flex-col gap-6">
      {!embedded && (
        <div className="flex flex-col gap-3">
          <p className="type-eyebrow-s text-content-muted">Review and sign</p>
          <PageHeading>{GROUP_TITLE[group]}</PageHeading>
          <p className="type-body-l text-mck-navy-80">
            We bundled these for easier review. Read each one in full, then sign. We keep a copy of
            everything you sign.
          </p>
          <p role="status" className="type-body-m text-content-brand font-semibold">
            {signedN} of {signedTotal} required {signedTotal === 1 ? "document" : "documents"}{" "}
            signed
          </p>
        </div>
      )}

      {s.scenarios.envelopeResent && (group === "credit" || group === "gpo") && (
        <Alert type="warning" title="Please sign again">
          {resentNote}
        </Alert>
      )}
      {group === "mfr" && (
        <Alert type="info">We only show manufacturer forms that apply to your practice.</Alert>
      )}

      <div className={cx("grid gap-6", !embedded && "lg:grid-cols-[18rem_minmax(0,1fr)]")}>
        {!embedded && (
          <nav aria-label="Documents in this bundle">
            <ul className="flex flex-col gap-1">
              {docs.map((d, i) => {
                const ok = isSigned(s, d.id, group);
                return (
                  <li key={d.id}>
                    <button
                      type="button"
                      aria-current={d.id === doc.id ? "true" : undefined}
                      onClick={() => setIdx(i)}
                      className={cx(
                        "type-body-m flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-full px-3 py-2 text-left",
                        d.id === doc.id
                          ? "bg-surface-subtle text-content-brand font-semibold"
                          : "text-mck-navy-80",
                        FOCUS,
                      )}
                    >
                      <span
                        aria-hidden="true"
                        className={cx(
                          "flex size-6 shrink-0 items-center justify-center rounded-full",
                          ok ? "bg-mck-teal-60 text-white" : "bg-mck-gray-20",
                        )}
                      >
                        {ok && <CheckIcon size={14} />}
                      </span>
                      <span>
                        {d.title}
                        <span className="sr-only">{ok ? " (signed)" : " (not signed)"}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>
        )}

        <Panel className="flex min-w-0 flex-col gap-4">
          <h2 className="type-h5 text-content-brand">{doc.title}</h2>
          <p className="type-body-m text-mck-navy-80">
            <span className="font-semibold">In one line: </span>
            {doc.summary}
          </p>
          {group === "credit" && preparer && (doc.id === "credit-app" || doc.id === "ach-auth") && (
            <p className="type-body-s text-content-muted">
              Prepared by {preparer.name} from the payment and bank details. You are only reviewing
              and signing.
            </p>
          )}
          <div
            ref={box}
            onScroll={onScroll}
            tabIndex={0}
            role="region"
            aria-label={`Full text of ${doc.title}. Scroll to the end to enable signing.`}
            className={cx("bg-surface-subtle h-72 overflow-y-auto rounded-2xl p-4", FOCUS)}
          >
            {fullText(doc).map((p, i) =>
              i === 0 ? (
                <h3 key={i} className="type-body-l text-content-brand mb-3 font-semibold">
                  {p}
                </h3>
              ) : (
                <p key={i} className="type-body-m text-content-brand mb-3">
                  {p}
                </p>
              ),
            )}
          </div>

          {signed ? (
            <Alert type="success" title="Signed">
              {s.signed[doc.id].name} signed on {s.signed[doc.id].at}.
            </Alert>
          ) : (
            <div className="flex flex-col gap-4">
              {!read[doc.id] && (
                <p className="type-body-s text-content-muted">
                  Scroll to the end of the document to turn on signing.
                </p>
              )}
              <TopLabel id={`sig-${doc.id}`} label="Type your full name to sign">
                <TextField
                  id={`sig-${doc.id}`}
                  label="Type your full name to sign"
                  labelHidden
                  autoComplete="name"
                  value={name}
                  disabled={!read[doc.id]}
                  onChange={(e) => setName(e.target.value)}
                />
              </TopLabel>
              {name.trim() && (
                <p aria-hidden="true" className="text-content-brand font-serif text-2xl italic">
                  {name}
                </p>
              )}
              <label className="type-body-m text-content-brand flex min-h-11 cursor-pointer items-start gap-3">
                <input
                  type="checkbox"
                  className="accent-primary mt-1 size-5 shrink-0"
                  checked={agree}
                  disabled={!read[doc.id]}
                  onChange={(e) => setAgree(e.target.checked)}
                />
                I have read this document and agree to sign it.
              </label>
              <div className="flex flex-wrap gap-3">
                <Button aria-disabled={!canSign} onClick={doSign}>
                  Sign {doc.title}
                </Button>
                {doc.optional && !embedded && (
                  <Button
                    variant="secondary"
                    onClick={() => setIdx(Math.min(idx + 1, docs.length - 1))}
                  >
                    Skip this optional page
                  </Button>
                )}
              </div>
            </div>
          )}
          <p role="status" className="type-body-m text-content-brand min-h-6">
            {msg}
          </p>
        </Panel>
      </div>

      {allDone && !embedded && (
        <Alert type="success" title="All required documents signed">
          Thank you.{" "}
          {persona.id === "primary"
            ? "Go back to your review."
            : "There is nothing else for you here."}
        </Alert>
      )}

      {!embedded && <SignedCopies group={group} />}

      {allDone && !embedded && (
        <div className="border-border-default flex justify-end border-t pt-5">
          <Button
            chevron="right"
            onClick={() =>
              go(persona.id === "primary" ? { name: "wizard", page: "review" } : { name: "tasks" })
            }
          >
            {persona.id === "primary" ? "Continue to review" : "Back to onboarding"}
          </Button>
        </div>
      )}
    </div>
  );
}
