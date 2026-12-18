// One part of an application as an accordion: label and status up front, details when opened.
// The primary contact's final review and a teammate's review of their own work both use it.

import { useState } from "react";
import { Button } from "@onboard/ui";
import { Avatar, cx, FOCUS, StatusChip } from "../ui/common";
import { PreviewButton } from "../ui/preview";
import { initialsOf } from "./owners";

export interface ReviewRowData {
  key: string;
  title: string;
  owner: string;
  ownerRole: string;
  left: string;
  status: "Done" | "In progress" | "Not started";
  edit: () => void;
  docs?: { id: string; title: string; note: string; fileName?: string }[];
}

/** One part of the application: label and status up front, details when opened. */
export function ReviewRow({ row: r, left }: { row: ReviewRowData; left: string[] }) {
  const [open, setOpen] = useState(false);
  const panel = `review-${r.key}`;
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen(!open)}
        className={cx(
          "flex min-h-16 w-full cursor-pointer flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-left hover:bg-[#f7fbfe]",
          FOCUS,
        )}
      >
        <Avatar initials={initialsOf(r.owner)} className="bg-mck-navy-100 text-white" size={40} />
        <span className="min-w-0 flex-1 basis-44">
          <span className="type-body-l text-content-brand block font-semibold">{r.title}</span>
          <span className="type-body-s text-content-muted block">
            {r.owner} · {r.ownerRole}
          </span>
        </span>
        <StatusChip status={r.status} />
        <svg
          viewBox="0 0 24 24"
          className={cx(
            "text-content-brand size-5 shrink-0 transition-transform motion-reduce:transition-none",
            open && "rotate-180",
          )}
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      <div
        id={panel}
        hidden={!open}
        className="flex flex-col gap-3 bg-[#f7fbfe] px-4 py-4 sm:pl-[4.5rem]"
      >
        <p className="type-body-m text-mck-navy-80">{r.left}</p>
        {left.length > 0 && (
          <ul className="type-body-m text-content-brand flex list-disc flex-col gap-1 pl-5">
            {left.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        )}
        {r.docs && r.docs.length > 0 && (
          <ul className="type-body-m text-mck-navy-80 border-border-default flex flex-col gap-1 border-t pt-3">
            {r.docs.map((d) => (
              <li key={d.id} className="flex flex-wrap justify-between gap-x-4">
                <span>{d.title}</span>
                <span className="text-content-muted flex flex-wrap items-center gap-x-3">
                  {d.note}
                  {d.fileName && <PreviewButton title={d.title} fileName={d.fileName} />}
                </span>
              </li>
            ))}
          </ul>
        )}
        <Button variant="secondary" className="self-start" onClick={r.edit}>
          Edit<span className="sr-only"> {r.title}</span>
        </Button>
      </div>
    </li>
  );
}
