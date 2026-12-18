// Contacts and delegation. The primary contact adds team members here, in a form (not by email),
// ticks what each person handles, and sees where each person is.

import { useId, useRef, useState } from "react";
import { Button, TextField } from "@onboard/ui";
import { CONTACT_ROLES, TASK_AREAS, defaultTasksForRole } from "../data/journey";
import { usePlayground } from "../state";
import type { Contact, ContactStatus } from "../types";
import { cx, FOCUS, LinkButton, Panel, SectionTitle, TopLabel } from "../ui/common";

const STATUS_STYLE: Record<ContactStatus, string> = {
  Invited: "bg-mck-blue-20",
  "Link expired": "bg-mck-red-20",
  Active: "bg-mck-teal-20",
};

function ContactStatusTag({ status }: { status: ContactStatus }) {
  return (
    <span
      className={cx(
        "type-body-s text-mck-navy-100 inline-flex min-h-7 items-center rounded-full px-3 py-1 font-medium",
        STATUS_STYLE[status],
      )}
    >
      {status}
    </span>
  );
}

export function ContactCard({ c, onResend }: { c: Contact; onResend: () => void }) {
  return (
    <li className="border-border-default bg-surface-default flex flex-col gap-2 rounded-2xl border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="type-body-l text-content-brand font-semibold">{c.name}</p>
          <p className="type-body-s text-content-muted">{c.role}</p>
        </div>
        <ContactStatusTag status={c.status} />
      </div>
      <p className="type-body-s text-mck-navy-80 break-words">
        {c.email} · {c.phone}
      </p>
      <p className="type-body-s text-mck-navy-80">
        <span className="font-semibold">Handles: </span>
        {c.tasks.length ? c.tasks.join(", ") : "Nothing assigned"}
      </p>
      {c.status === "Link expired" && (
        <div>
          <Button variant="secondary" onClick={onResend}>
            Send a new link<span className="sr-only"> to {c.name}</span>
          </Button>
        </div>
      )}
    </li>
  );
}

/** In the side panel the form sits directly under the panel title, without a second card. */
function FormShell({ bare, children }: { bare: boolean; children: React.ReactNode }) {
  return bare ? <div>{children}</div> : <Panel>{children}</Panel>;
}

export function ContactsPanel({
  show = "both",
  onAdded,
  collapsible = false,
}: {
  show?: "form" | "list" | "both";
  /** The list starts closed behind a "Your team (n)" button, so the content below is easier to reach. */
  collapsible?: boolean;
  /** Called after a team member is added (e.g. to close the side panel). */
  onAdded?: () => void;
}) {
  const { s, addContact, resendLink } = usePlayground();
  const [form, setForm] = useState({
    name: "",
    email: "",
    phone: "",
    role: "",
    tasks: [] as string[],
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [added, setAdded] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(!collapsible);
  const listId = useId();
  const roleId = useId();
  const nameRef = useRef<HTMLInputElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const phoneRef = useRef<HTMLInputElement>(null);
  const roleRef = useRef<HTMLSelectElement>(null);
  const refs: Record<string, React.RefObject<HTMLElement | null>> = {
    name: nameRef,
    email: emailRef,
    phone: phoneRef,
    role: roleRef,
  };

  function setRole(role: string) {
    const next = { ...form, role, tasks: defaultTasksForRole(role) };
    setForm(next);
    if (touched.role) setErrors((e) => ({ ...e, role: check("role", next) }));
  }

  /** One rule per field, so blur and submit say the same thing. Empty string means valid. */
  function check(field: string, f: typeof form): string {
    if (field === "name") return f.name.trim() ? "" : "Enter their full name.";
    if (field === "email") {
      const email = f.email.trim().toLowerCase();
      if (!/^\S+@\S+\.\S+$/.test(email)) return "Enter an email like name@practice.com.";
      if (s.contacts.some((c) => c.email.toLowerCase() === email))
        return "That email is already on your team.";
      return "";
    }
    if (field === "phone")
      return f.phone.replace(/\D/g, "").length === 10 ? "" : "Enter a 10-digit phone number.";
    if (field === "role") return f.role ? "" : "Choose what they do at the practice.";
    return "";
  }

  function onBlur(field: string) {
    setTouched((t) => ({ ...t, [field]: true }));
    setErrors((e) => ({ ...e, [field]: check(field, form) }));
  }

  /** Once a field has been left, re-check as they type so the error clears the moment it is fixed. */
  function change(field: "name" | "email" | "phone", value: string) {
    const next = { ...form, [field]: value };
    setForm(next);
    if (touched[field]) setErrors((e) => ({ ...e, [field]: check(field, next) }));
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const fields = ["name", "email", "phone", "role"];
    const next: Record<string, string> = {};
    for (const f of fields) {
      const msg = check(f, form);
      if (msg) next[f] = msg;
    }
    setErrors(next);
    setTouched({ name: true, email: true, phone: true, role: true });
    setAdded(null);
    const firstBad = fields.find((f) => next[f]);
    if (firstBad) {
      refs[firstBad].current?.focus();
      return;
    }
    addContact({ ...form, name: form.name.trim(), email: form.email.trim() });
    setAdded(`${form.name.trim()} added. We will send them an invitation link.`);
    setForm({ name: "", email: "", phone: "", role: "", tasks: [] });
    setErrors({});
    setTouched({});
    if (onAdded) onAdded();
    else nameRef.current?.focus();
  }

  return (
    <div className="flex flex-col gap-6">
      {show !== "list" && (
        <FormShell bare={Boolean(onAdded)}>
          <form
            onSubmit={submit}
            noValidate
            className="flex flex-col gap-5"
            aria-labelledby={onAdded ? undefined : "add-team-member"}
            aria-label={onAdded ? "Add new person" : undefined}
          >
            {!onAdded && <SectionTitle id="add-team-member">Add new person</SectionTitle>}
            <p className={cx("type-body-s text-mck-navy-80", onAdded && "-mt-5")}>
              Each person sees only the items you assign, so nobody has to learn the whole process.
            </p>
            <p className="type-body-s text-content-muted">All fields are required.</p>
            <div className="flex flex-col gap-6">
              <TopLabel id="c-name" label="Full name">
                <TextField
                  ref={nameRef}
                  id="c-name"
                  label="Full name"
                  labelHidden
                  autoComplete="off"
                  required
                  value={form.name}
                  errorText={errors.name}
                  onBlur={() => onBlur("name")}
                  onChange={(e) => change("name", e.target.value)}
                />
              </TopLabel>
              <TopLabel id="c-email" label="Email">
                <TextField
                  ref={emailRef}
                  id="c-email"
                  label="Email"
                  labelHidden
                  type="email"
                  inputMode="email"
                  autoComplete="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  required
                  helperText="We send their invitation link here."
                  value={form.email}
                  errorText={errors.email}
                  onBlur={() => onBlur("email")}
                  onChange={(e) => change("email", e.target.value)}
                />
              </TopLabel>
              <TopLabel id="c-phone" label="Phone">
                <TextField
                  ref={phoneRef}
                  id="c-phone"
                  label="Phone"
                  labelHidden
                  type="tel"
                  inputMode="tel"
                  autoComplete="off"
                  required
                  helperText="10 digits, for example (617) 555-0100."
                  value={form.phone}
                  errorText={errors.phone}
                  onBlur={() => onBlur("phone")}
                  onChange={(e) => change("phone", e.target.value)}
                />
              </TopLabel>
              <div className="flex flex-col gap-1">
                <label htmlFor={roleId} className="type-body-s text-content-brand font-medium">
                  Role
                </label>
                <select
                  ref={roleRef}
                  id={roleId}
                  value={form.role}
                  required
                  onChange={(e) => setRole(e.target.value)}
                  onBlur={() => onBlur("role")}
                  aria-invalid={Boolean(errors.role)}
                  aria-describedby={errors.role ? `${roleId}-err` : `${roleId}-hint`}
                  className={cx(
                    "type-body-m text-content-brand bg-surface-default min-h-11 w-full cursor-pointer rounded-xl border px-3",
                    errors.role ? "border-border-error border-2" : "border-mck-gray-60",
                    FOCUS,
                  )}
                >
                  <option value="">Choose a role</option>
                  {CONTACT_ROLES.map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
                {errors.role ? (
                  <p id={`${roleId}-err`} role="alert" className="type-body-s text-content-error">
                    {errors.role}
                  </p>
                ) : (
                  <p id={`${roleId}-hint`} className="type-body-s text-content-muted">
                    This sets which sections we suggest for them.
                  </p>
                )}
              </div>
            </div>

            <fieldset className="flex flex-col gap-1">
              <legend className="type-body-s text-content-brand mb-1 font-medium">
                What should they handle?
              </legend>
              <p className="type-body-s text-content-muted mb-1">
                We pre-tick what usually fits their role. Change it any time.
              </p>
              <div className="grid gap-x-4 min-[480px]:grid-cols-2">
                {TASK_AREAS.map((t) => (
                  <label
                    key={t}
                    className="type-body-m text-content-brand flex min-h-11 cursor-pointer items-center gap-3"
                  >
                    <input
                      type="checkbox"
                      className="accent-primary size-5 shrink-0"
                      checked={form.tasks.includes(t)}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          tasks: e.target.checked
                            ? [...form.tasks, t]
                            : form.tasks.filter((x) => x !== t),
                        })
                      }
                    />
                    {t}
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit">Add to my team</Button>
              <p role="status" className="type-body-m text-content-brand">
                {added}
              </p>
            </div>
          </form>
        </FormShell>
      )}

      {show !== "form" && (
        <section aria-labelledby="team-list" className="flex flex-col gap-3">
          {collapsible ? (
            <h2 id="team-list" className="type-h5 text-content-brand">
              <button
                type="button"
                aria-expanded={listOpen}
                aria-controls={listId}
                onClick={() => setListOpen((o) => !o)}
                className={cx(
                  "flex min-h-11 w-full cursor-pointer items-center justify-between gap-3 rounded-2xl border border-[#d6e8f3] bg-white px-4 py-2 text-left",
                  FOCUS,
                )}
              >
                <span>
                  Your team ({s.contacts.length})
                  {!listOpen && (
                    <span className="type-body-s text-content-muted block font-normal">
                      Show everyone on your team
                    </span>
                  )}
                </span>
                <svg
                  viewBox="0 0 24 24"
                  className={cx(
                    "size-5 shrink-0 transition-transform motion-reduce:transition-none",
                    listOpen && "rotate-180",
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
            </h2>
          ) : (
            <SectionTitle id="team-list">Your team ({s.contacts.length})</SectionTitle>
          )}
          <ul id={listId} hidden={!listOpen} className="grid gap-3 lg:grid-cols-2">
            {s.contacts.map((c) => (
              <ContactCard key={c.id} c={c} onResend={() => resendLink(c.id)} />
            ))}
          </ul>
          {show === "both" && (
            <LinkButton className="self-start" onClick={() => nameRef.current?.focus()}>
              Add a team member
            </LinkButton>
          )}
        </section>
      )}
    </div>
  );
}
