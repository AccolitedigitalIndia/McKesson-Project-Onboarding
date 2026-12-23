// Author: Mehzabeen Malik
//
// DataTable: the work-queue table (Figma "UI – Dashboard", List/Onboarding Specialist 2305:53729):
// 16px corners, a Blue · 10 header of Link Blue S Medium labels with the 16/down arrow, 64px
// rows on 0.5px Light Blue · 40 rules, the row's square expand toggle on the left and the round
// arrow on the right. A row with a call to action ("Start Onboarding") shows it over the row's
// end on a white fade (`rowOverlay`).
// A CSS grid per row inside ARIA table roles, so columns can mix fixed and flexible widths and a
// row can open a full-width detail panel under it. An open row (2340:19822) turns Blue · 10:
// with `expansion.title` its cells give way to a white toggle, the title and `expansion.action`
// ("View Full Details"), and the panel (`render`, e.g. a SummaryPanel) fills the width under it.
// Headers sort (aria-sort says how) and can
// carry an info note. When the table is narrower than its columns need, columns marked
// `collapse` drop out (highest first) and show in the row's detail panel instead; past that the
// table scrolls sideways inside its card. Values from the --table-* tokens.
// <CellText> is the text of a cell that is not the default Navy: muted, or an error (a late date).

import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import { IconButton } from "./Controls";
import { Toggletip } from "./Toggletip";
import { SimpleDropdown } from "./SimpleDropdown";
import { cx } from "./cx";
import { ChevronDownGlyph } from "./glyphs";

const CELL_TEXT = {
  muted: "text-(--table-sub-fg)",
  danger: "text-(--table-danger-fg) font-medium",
  strong: "font-medium",
} as const;

const CELL_ICON = {
  warning: "text-(--table-icon-warning)",
  success: "text-(--table-icon-success)",
} as const;

export interface CellTextProps {
  children: ReactNode;
  /** "muted" Gray · 60, "danger" Error Red Medium, "strong" Medium. Default: the row's Navy. */
  tone?: keyof typeof CELL_TEXT;
  /** A 16px icon before the text, in its own colour. */
  icon?: ComponentType<{ size?: number; className?: string }>;
  iconTone?: keyof typeof CELL_ICON;
  /** Shown on hover (say, why a date is red). */
  title?: string;
  className?: string;
}

export function CellText({
  children,
  tone,
  icon: Icon,
  iconTone,
  title,
  className,
}: CellTextProps) {
  return (
    <span
      title={title}
      className={cx(tone && CELL_TEXT[tone], Icon && "inline-flex items-center gap-1.5", className)}
    >
      {Icon && <Icon size={16} className={cx("shrink-0", iconTone && CELL_ICON[iconTone])} />}
      {children}
    </span>
  );
}

export type SortDirection = "asc" | "desc";

export interface SortState {
  key: string;
  direction: SortDirection;
}

export interface DataTableColumn<T> {
  key: string;
  header: string;
  /** A note behind an info button next to the header. */
  info?: string;
  /** A CSS grid track, e.g. "120px" or "minmax(175px, 1.4fr)". */
  width: string;
  sortable?: boolean;
  /** May be hidden when space is short; higher numbers go first. Hidden columns are passed
   * to `expansion.render`, so the detail panel can show them. */
  collapse?: number;
  cell: (row: T) => ReactNode;
}

export interface DataTableExpansion<T> {
  isExpanded: (row: T) => boolean;
  onToggle: (row: T) => void;
  /** The detail panel. `hidden`: the columns left out for lack of space. */
  render: (row: T, hidden: DataTableColumn<T>[]) => ReactNode;
  /** The toggle's name, e.g. the practice: "Expand Whitfield Cardiology". */
  label: (row: T) => string;
  /** The open row's heading. With it, an open row shows the toggle, this and `action` in place
   * of its cells (they are in the panel); without it the cells stay. */
  title?: (row: T) => ReactNode;
  /** At the end of the open row's heading, e.g. a "View Full Details" button. */
  action?: (row: T) => ReactNode;
}

export interface DataTableProps<T> {
  /** The table's name for screen readers. */
  label: string;
  columns: DataTableColumn<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  sort?: SortState;
  onSort?: (key: string) => void;
  expansion?: DataTableExpansion<T>;
  /** A last cell per row, e.g. an "open" arrow. */
  rowAction?: (row: T) => ReactNode;
  /** The last cell's width, the same in every row so the columns line up (default 28px). */
  rowActionWidth?: string;
  /** A call to action at the row's end, on white (Figma: "Start Onboarding"). It replaces
   * nothing: the row's cells stay in the table for screen readers. A cell it only partly covers
   * makes room, so its text wraps beside the button and never runs under it; a cell with too
   * little room left, or fully behind it, is covered. Return null (not a component that renders
   * nothing) for a row with no call to action: any element covers that row's last cells. The
   * `rowAction` cell behind it is inert (out of the tab order). */
  rowOverlay?: (row: T) => ReactNode;
  /** Below this width the table scrolls sideways (default: what the visible columns need). */
  minWidth?: number;
  className?: string;
}

const CELL = "min-w-0";

function ChevronUpGlyph() {
  return <ChevronDownGlyph className="rotate-180" />;
}
const GAP = 16;
/** A cell partly behind a row's call to action keeps its text if at least this much is left. */
const MIN_CELL_ROOM = 48;

/** Makes room in the cells a row's call to action partly covers, so text wraps beside it. */
function makeRoomForCallsToAction(root: HTMLElement) {
  const cellsOf = (el: Element) =>
    Array.from(el.querySelectorAll<HTMLElement>("[data-table-cell]"));
  for (const cell of cellsOf(root)) cell.style.paddingRight = "";
  for (const cta of Array.from(root.querySelectorAll<HTMLElement>("[data-table-cta]"))) {
    const edge = cta.getBoundingClientRect().left;
    for (const cell of cta.parentElement ? cellsOf(cta.parentElement) : []) {
      const box = cell.getBoundingClientRect();
      const covered = box.right - edge;
      if (covered > 0 && box.width - covered >= MIN_CELL_ROOM)
        cell.style.paddingRight = `${Math.ceil(covered)}px`;
    }
  }
}

/** The smallest width a grid track takes: "120px" -> 120, "minmax(175px, 1fr)" -> 175. */
function trackPx(track: string): number {
  const m = /(\d+(?:\.\d+)?)px/.exec(track);
  return m ? Number(m[1]) : 100;
}

export function DataTable<T>({
  label,
  columns,
  rows,
  rowKey,
  sort,
  onSort,
  expansion,
  rowAction,
  rowActionWidth = "28px",
  rowOverlay,
  minWidth,
  className,
}: DataTableProps<T>) {
  const wrap = useRef<HTMLDivElement>(null);
  const [available, setAvailable] = useState(Number.POSITIVE_INFINITY);
  useLayoutEffect(() => {
    const el = wrap.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => entry && setAvailable(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // After every render of a table that has calls to action: rows, columns and the calls
  // themselves can all have changed. A table without them does no layout work here.
  const hasCalls = rowOverlay !== undefined;
  useLayoutEffect(() => {
    if (hasCalls && wrap.current) makeRoomForCallsToAction(wrap.current);
  });
  const tableId = useId();
  const detailsId = (key: string) => `${tableId}-details-${key}`;

  const extra = (expansion ? 32 + GAP : 0) + (rowAction ? trackPx(rowActionWidth) + GAP : 0) + 36;
  const need = (cols: DataTableColumn<T>[]) =>
    cols.reduce((sum, c) => sum + trackPx(c.width), 0) + (cols.length - 1) * GAP + extra;
  const visible = [...columns];
  for (const col of columns
    .filter((c) => c.collapse !== undefined)
    .sort((a, b) => (b.collapse ?? 0) - (a.collapse ?? 0))) {
    if (need(visible) <= available) break;
    visible.splice(visible.indexOf(col), 1);
  }
  const hidden = columns.filter((c) => !visible.includes(c));

  const tracks = [
    expansion ? "32px" : null,
    ...visible.map((c) => c.width),
    rowAction ? rowActionWidth : null,
  ]
    .filter(Boolean)
    .join(" ");
  const grid = { gridTemplateColumns: tracks };
  // An open row has fewer cells than the header has columns: its cells say how many they span,
  // so a screen reader still counts the row as part of the same table.
  const columnCount = (expansion ? 1 : 0) + visible.length + (rowAction ? 1 : 0);
  const overlays = new Map<string, ReactNode>();
  if (rowOverlay)
    for (const row of rows) {
      const content = rowOverlay(row);
      if (content)
        overlays.set(
          rowKey(row),
          <span
            role="cell"
            data-table-cta
            className="bg-(image:--table-cta-fade) min-w-(--table-cta-fade-width) absolute inset-y-0 right-0 flex items-center justify-end pl-6 pr-5"
          >
            {content}
          </span>,
        );
    }
  const rowClass =
    "grid min-h-(--table-row-height) items-center gap-4 border-b-[0.5px] border-(--table-border) py-2 pr-5 pl-5 text-xs leading-4 last:border-b-0";

  return (
    <div ref={wrap} className={cx("overflow-x-auto", className)}>
      <div
        role="table"
        aria-label={label}
        style={{ minWidth: minWidth ?? need(visible) }}
        className="bg-(--table-bg) rounded-(--table-radius) border-(--table-border) text-(--table-fg) border-[0.5px]"
      >
        <div role="rowgroup">
          <div
            role="row"
            style={grid}
            className={cx(
              rowClass,
              "bg-(--table-header-bg) text-(--table-header-fg) rounded-t-(--table-radius) font-medium",
            )}
          >
            {expansion && <span role="columnheader" aria-label="Details" className="sr-only" />}
            {visible.map((col, index) => {
              const active = sort?.key === col.key;
              const ariaSort = active
                ? sort?.direction === "asc"
                  ? "ascending"
                  : "descending"
                : col.sortable
                  ? "none"
                  : undefined;
              return (
                <span
                  key={col.key}
                  role="columnheader"
                  aria-sort={ariaSort}
                  // With an expand toggle the first heading starts above the toggle, so it lines
                  // up with the toggles below it instead of with the first column's cells.
                  style={expansion && index === 0 ? { gridColumn: "1 / span 2" } : undefined}
                  className="inline-flex min-w-0 items-center gap-0.5"
                >
                  {col.sortable && onSort ? (
                    // The DS Dropdown: the whole header is the control (7536:2698).
                    <SimpleDropdown
                      onClick={() => onSort(col.key)}
                      aria-label={`Sort by ${col.header}`}
                      flipped={active && sort?.direction === "asc"}
                      className="my-0"
                    >
                      {col.header}
                    </SimpleDropdown>
                  ) : (
                    <span className="py-2">{col.header}</span>
                  )}
                  {col.info && <Toggletip text={col.info} label={`About ${col.header}`} />}
                </span>
              );
            })}
            {rowAction && <span role="columnheader" aria-label="Open" />}
          </div>
        </div>
        <div role="rowgroup">
          {rows.map((row) => {
            const key = rowKey(row);
            const open = expansion?.isExpanded(row) ?? false;
            if (open && expansion?.title)
              return (
                <div
                  key={key}
                  className="bg-(--table-expanded-bg) outline-(--table-expanded-border) last:rounded-b-(--table-radius) relative overflow-hidden outline-[0.5px]"
                >
                  <div
                    role="row"
                    className="flex items-center justify-between gap-4 px-5 pb-5 pt-3.5"
                  >
                    <span
                      role="cell"
                      aria-colspan={expansion.action ? columnCount - 1 : columnCount}
                      className="flex min-w-0 items-center gap-4"
                    >
                      <IconButton
                        shape="squareLight"
                        icon={ChevronUpGlyph}
                        label={`Collapse ${expansion.label(row)}`}
                        aria-expanded
                        aria-controls={detailsId(key)}
                        onClick={() => expansion.onToggle(row)}
                      />
                      <span className="text-(--table-fg) truncate text-base font-semibold leading-6">
                        {expansion.title(row)}
                      </span>
                    </span>
                    {expansion.action && <span role="cell">{expansion.action(row)}</span>}
                  </div>
                  <div role="row" id={detailsId(key)}>
                    <div role="cell" aria-colspan={columnCount}>
                      {expansion.render(row, hidden)}
                    </div>
                  </div>
                </div>
              );
            return (
              <div key={key} className="border-(--table-border) border-b-[0.5px] last:border-b-0">
                <div role="row" style={grid} className={cx(rowClass, "relative border-b-0")}>
                  {expansion && (
                    <span role="cell">
                      <IconButton
                        shape="square"
                        icon={open ? ChevronUpGlyph : ChevronDownGlyph}
                        label={`${open ? "Collapse" : "Expand"} ${expansion.label(row)}`}
                        aria-expanded={open}
                        aria-controls={open ? detailsId(key) : undefined}
                        onClick={() => expansion.onToggle(row)}
                      />
                    </span>
                  )}
                  {visible.map((col) => (
                    <span key={col.key} role="cell" data-table-cell className={CELL}>
                      {col.cell(row)}
                    </span>
                  ))}
                  {rowAction && (
                    // Behind a call to action the last cell cannot be seen or clicked: inert, so
                    // the keyboard never lands on a control it cannot see.
                    <span role="cell" inert={overlays.has(key) || undefined}>
                      {rowAction(row)}
                    </span>
                  )}
                  {overlays.get(key)}
                </div>
                {open && expansion && (
                  <div role="row" id={detailsId(key)} className="bg-(--table-expanded-bg) p-5">
                    <div role="cell" aria-colspan={columnCount}>
                      {expansion.render(row, hidden)}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
