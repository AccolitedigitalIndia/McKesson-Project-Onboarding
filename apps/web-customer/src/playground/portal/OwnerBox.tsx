// The top of every section: the section's title and, at the same level, who owns it.
// The owner is a name with a pencil. For Dr. Patel the pencil opens a side panel with the team,
// so he can pick someone and confirm. A teammate sees the same header with no pencil.

import { useState, type ReactNode } from "react";
import { Button } from "@onboard/ui";
import { Choice, ChoiceGroup } from "../ui/Choice";
import { Avatar, cx, FOCUS, PencilGlyph, SidePanel } from "../ui/common";
import { initialsOf, type SectionState } from "./owners";

export interface OwnerOption {
  /** A contact id, or "" for the practice lead. */
  value: string;
  name: string;
  role: string;
  /** This person's role usually handles this category. */
  suggested?: boolean;
}

export interface OwnerPicker {
  value: string;
  options: OwnerOption[];
  onChange: (id: string) => void;
}

function OwnerPanel({
  title,
  picker,
  open,
  onClose,
}: {
  title: string;
  picker: OwnerPicker;
  open: boolean;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(picker.value);
  return (
    <SidePanel open={open} onClose={onClose} title={`Who owns ${title}?`}>
      <div className="flex flex-col gap-6">
        <p className="type-body-m text-mck-navy-80">
          The owner sees this section in their tasks and answers it. You can change this any time.
        </p>
        <ChoiceGroup
          name="section-owner"
          legend="Section owner"
          hideLegend
          value={draft}
          onChange={setDraft}
        >
          {picker.options.map((o) => (
            <Choice
              key={o.value || "lead"}
              value={o.value}
              title={o.name}
              description={o.role}
              tag={o.suggested ? "Usually handles this" : undefined}
            />
          ))}
        </ChoiceGroup>
        <div className="flex flex-wrap gap-3">
          <Button
            onClick={() => {
              picker.onChange(draft);
              onClose();
            }}
          >
            Confirm owner
          </Button>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
        </div>
      </div>
    </SidePanel>
  );
}

export function OwnerBox({
  title,
  eyebrow,
  name,
  role,
  you,
  status,
  avatarClass = "bg-mck-navy-100 text-white",
  detail,
  picker,
  progress,
  children,
}: {
  /** The section's title, shown as the page heading. */
  title: string;
  eyebrow?: string;
  name: string;
  role: string;
  /** The person looking at the screen owns this section. */
  you?: boolean;
  status: SectionState;
  avatarClass?: string;
  detail?: string;
  picker?: OwnerPicker;
  /** How far this part is. */
  progress?: { done: number; total: number };
  /** Shown between the step line and the title, such as the parts navigation. */
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const ownerBlock = (
    <section
      aria-label={`Owner of ${title}`}
      className="border-mck-blue-40 flex shrink-0 items-center gap-2 rounded-2xl border bg-[#e1f1fb] py-1.5 pl-2 pr-3 max-sm:hidden"
    >
      <Avatar initials={initialsOf(name)} size={28} className={avatarClass} />
      <div className="min-w-0">
        <p className="text-content-brand text-[13px] font-semibold leading-tight">
          {you ? `${name} (you)` : name}
        </p>
        <p className="text-content-muted text-[11px] leading-tight max-sm:hidden">Owner · {role}</p>
        <p className="mt-0.5 flex items-center gap-1 text-[11px] font-medium leading-tight text-[#4b3a5a]">
          <span
            aria-hidden="true"
            className={cx(
              "size-2 rounded-full",
              status === "Done"
                ? "bg-mck-teal-60"
                : status === "In progress"
                  ? "bg-mck-blue-100"
                  : "bg-mck-gray-20 ring-1 ring-[#b8c4cf]",
            )}
          />
          {status}
        </p>
      </div>
      {picker && (
        <>
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-haspopup="dialog"
            aria-label={`Change owner of ${title}`}
            className={cx(
              "text-content-link flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full hover:bg-[#eef8fe]",
              FOCUS,
            )}
          >
            <PencilGlyph size={16} />
          </button>
        </>
      )}
    </section>
  );
  const statusDot = (
    <span
      aria-hidden="true"
      className={cx(
        "size-2 rounded-full",
        status === "Done"
          ? "bg-mck-teal-60"
          : status === "In progress"
            ? "bg-mck-blue-100"
            : "bg-mck-gray-20 ring-1 ring-[#b8c4cf]",
      )}
    />
  );
  // Phones: a small owner chip sits beside the title instead of a block of its own.
  const compactOwner = (
    <div
      className="flex shrink-0 items-center gap-1 sm:hidden"
      aria-label={`Owner: ${name}, ${status}`}
      title={`${name} · ${status}`}
    >
      <span className="relative">
        <Avatar initials={initialsOf(name)} size={24} className={avatarClass} />
        <span className="absolute -bottom-0.5 -right-0.5 flex rounded-full bg-white p-px">
          {statusDot}
        </span>
      </span>
      <span className="text-content-brand text-[12px] font-semibold">
        {you ? "You" : name.split(" ")[0]}
      </span>
      {picker && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-haspopup="dialog"
          aria-label={`Change owner of ${title}`}
          className={cx(
            "text-content-link -mr-2 flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full",
            FOCUS,
          )}
        >
          <PencilGlyph size={14} />
        </button>
      )}
    </div>
  );
  return (
    <header className="flex flex-col gap-3">
      {picker && open && (
        <OwnerPanel title={title} picker={picker} open={open} onClose={() => setOpen(false)} />
      )}
      {eyebrow && <p className="type-eyebrow-s text-content-muted max-lg:hidden">{eyebrow}</p>}
      {children && (
        <div className="border-mck-blue-40 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-y-[0.5px] py-1 max-sm:border-y-0 max-sm:py-0">
          <div className="min-w-0 flex-1">{children}</div>
          {ownerBlock}
        </div>
      )}
      <div className="flex items-center justify-between gap-x-6 gap-y-4 max-sm:order-first sm:flex-wrap">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="type-h3 text-content-brand">{title}</h1>
          {progress && progress.total > 0 && (
            <p className="type-body-s text-content-muted">
              {progress.done} of {progress.total} done
            </p>
          )}
        </div>
        {compactOwner}
        {!children && ownerBlock}
      </div>
      {detail && <p className="type-body-s text-content-muted">{detail}</p>}
    </header>
  );
}
