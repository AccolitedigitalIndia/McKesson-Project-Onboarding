// Author: Mehzabeen Malik
//
// Pagination (Figma "UI – Dashboard", Table Pagination 2317:59001): a 56px pill under a table:
// "Showing 1-10 of 24 assigned cases" on the left; on the right the page box ("1 of 3 pages",
// type a page and press Enter) and the previous / next chevrons, between 0.5px rules. Under
// 640px it does not fit on one line: the summary sits on top and the controls in a row under
// it, with narrower arrow buttons, in a 16px-corner box. Values from the --pagination-* tokens.

import { useEffect, useId, useState } from "react";
import { Chevron } from "./Chevron";
import { cx } from "./cx";

export interface PaginationProps {
  /** 1-based. */
  page: number;
  pageCount: number;
  onPageChange: (page: number) => void;
  /** e.g. "Showing 1-10 of 24 assigned cases". Announced when it changes. */
  summary: string;
  /** e.g. (n) => `of ${n} pages`. */
  ofPages?: (pageCount: number) => string;
  pageLabel?: string;
  previousLabel?: string;
  nextLabel?: string;
  className?: string;
}

const NAV =
  "border-(--pagination-border) text-(--pagination-accent) flex h-full cursor-pointer items-center border-l-[0.5px] px-4 sm:px-9 disabled:cursor-not-allowed disabled:opacity-35 not-disabled:hover:bg-(--control-hover-bg) focus-visible:outline-1 focus-visible:-outline-offset-4 focus-visible:outline-(--control-focus-ring) sm:last:rounded-r-full";

export function Pagination({
  page,
  pageCount,
  onPageChange,
  summary,
  ofPages = (n) => `of ${n} ${n === 1 ? "page" : "pages"}`,
  pageLabel = "Page",
  previousLabel = "Previous page",
  nextLabel = "Next page",
  className,
}: PaginationProps) {
  const inputId = useId();
  const [draft, setDraft] = useState(String(page));
  useEffect(() => setDraft(String(page)), [page]);
  const clamp = (p: number) => Math.min(Math.max(1, p), Math.max(1, pageCount));
  const go = (p: number) => onPageChange(clamp(p));
  /** The typed page, brought into range. The box shows where it went: a number past the last
   * page that lands on the current page would otherwise stay in the box, since `page` did not
   * change. */
  const submit = () => {
    const target = clamp(Number(draft));
    setDraft(String(target));
    onPageChange(target);
  };

  return (
    <nav
      aria-label={pageLabel}
      className={cx(
        "sm:h-(--pagination-height) border-(--pagination-border) text-(--pagination-fg) flex flex-col rounded-2xl border-[0.5px] sm:flex-row sm:items-center sm:justify-between sm:rounded-full sm:pl-6",
        className,
      )}
    >
      <p role="status" className="m-0 px-4 py-3 text-sm leading-[21px] sm:p-0">
        {summary}
      </p>
      <div className="border-(--pagination-border) flex h-11 items-center justify-between border-t-[0.5px] sm:h-full sm:justify-start sm:border-t-0">
        <div className="border-(--pagination-border) flex h-full flex-1 items-center gap-2.5 px-4 text-xs sm:flex-none sm:border-l-[0.5px] sm:px-5">
          <label htmlFor={inputId} className="sr-only">
            {pageLabel}
          </label>
          <input
            id={inputId}
            inputMode="numeric"
            value={draft}
            onChange={(e) => setDraft(e.target.value.replace(/\D/g, "").slice(0, 4))}
            onBlur={() => setDraft(String(page))}
            onKeyDown={(e) => {
              if (e.key === "Enter" && draft) submit();
            }}
            className="border-(--pagination-accent) text-(--pagination-accent) focus-visible:outline-(--control-focus-ring) size-[30px] rounded-md border text-center text-xs outline-none focus-visible:outline-1 focus-visible:outline-offset-2"
          />
          <span>{ofPages(pageCount)}</span>
        </div>
        <button
          type="button"
          aria-label={previousLabel}
          disabled={page <= 1}
          onClick={() => go(page - 1)}
          className={NAV}
        >
          <Chevron direction="left" className="size-5" />
        </button>
        <button
          type="button"
          aria-label={nextLabel}
          disabled={page >= pageCount}
          onClick={() => go(page + 1)}
          className={NAV}
        >
          <Chevron direction="right" className="size-5" />
        </button>
      </div>
    </nav>
  );
}
