import { useState, type ReactNode } from "react";

// Small building blocks shared by the Workflow Test Console tabs.

export function when(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "";
}

/** A date and time on a 24-hour clock, to the second (2026-12-21 18:05:03). */
export function when24(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  );
}

/** The message of a failed call, for showing next to the control that made it. */
export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export function Card({
  title,
  children,
  collapsible = false,
}: {
  title?: ReactNode;
  children: ReactNode;
  /** The heading opens and closes the card (open at first). */
  collapsible?: boolean;
}) {
  const [open, setOpen] = useState(true);
  return (
    <section className="border-slate-20 mb-4 rounded-lg border bg-white p-4">
      {title && collapsible ? (
        <h2 className="text-slate mb-2 text-lg font-semibold">
          <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            {open ? "\u25be" : "\u25b8"} {title}
          </button>
        </h2>
      ) : title ? (
        <h2 className="text-slate mb-2 text-lg font-semibold">{title}</h2>
      ) : null}
      {open ? children : null}
    </section>
  );
}

export function Muted({ children }: { children: ReactNode }) {
  return <div className="text-slate-80 text-sm">{children}</div>;
}

export function Problem({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="text-error-text text-sm">
      {children}
    </div>
  );
}

/** An event type with the "Event" marker, so an event is told apart from any other text. */
export function EventTag({ type }: { type: string }) {
  return (
    <span
      title={`Event type: ${type}`}
      className="bg-slate-10 text-slate inline-flex items-center gap-1 rounded border border-purple-500 px-1.5 py-0.5 font-mono text-xs"
    >
      <b className="font-sans">Event</b>
      {type}
    </span>
  );
}

export function Tag({ children, title }: { children: ReactNode; title?: string }) {
  return (
    <span title={title} className="bg-slate-10 text-slate mr-1 inline-block rounded px-1.5 text-xs">
      {children}
    </span>
  );
}

/** A tag on anything that is simulated; `why` is the reason, shown on hover. */
export function MockTag({ why }: { why: string | null }) {
  return why ? (
    <span title={why} className="mr-1 inline-block rounded bg-red-200 px-1.5 text-xs text-red-900">
      mock
    </span>
  ) : null;
}

/** A column's key: its header text when that is a string (the columns of a table are fixed), else
 *  its place. */
const columnKey = (header: ReactNode, index: number): string =>
  typeof header === "string" ? `${header}:${index}` : String(index);

export function DataTable({
  head,
  rows,
  highlight,
  flex,
}: {
  head: ReactNode[];
  rows: { key: string; cells: ReactNode[]; mock?: boolean }[];
  highlight?: boolean;
  flex?: Record<number, string>;
}) {
  return (
    // no scroll bar unless a row is wider than the page; ``flex`` columns (index to width class)
    // take the free width and cut their text with "..." instead of widening the table
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-sm">
        <thead>
          <tr>
            {head.map((cell, index) => (
              <th
                key={columnKey(cell, index)}
                className="border-slate-20 border-b px-2 py-1 font-semibold"
              >
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className={highlight && row.mock ? "bg-red-100" : undefined}>
              {row.cells.map((cell, index) => (
                <td
                  key={columnKey(head[index], index)}
                  className={
                    "border-slate-10 border-b px-2 py-1 align-top" +
                    (flex?.[index] ? ` max-w-0 ${flex[index]}` : "")
                  }
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A plain button of the console (a dev tool: the shared Button is for the product's screens). */
export function ConsoleButton({
  children,
  onClick,
  disabled,
  primary,
  title,
  type = "button",
}: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  primary?: boolean;
  title?: string;
  type?: "button" | "submit";
}) {
  return (
    <button
      type={type}
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={
        "rounded border px-3 py-1 text-sm disabled:cursor-not-allowed disabled:opacity-50 " +
        (primary
          ? "border-transparent bg-sky-700 text-white hover:bg-sky-800"
          : "border-slate-40 text-slate hover:bg-slate-10 bg-white")
      }
    >
      {children}
    </button>
  );
}

export const inputClass = "border-slate-40 rounded border px-2 py-1 text-sm";
