// Author: Mehzabeen Malik
//
// Pagination (Figma "UI – Dashboard", Table Pagination 2317:59001): a 56px pill under a table:
// "Showing 1-10 of 24 assigned cases" on the left; on the right the page box ("1 of 3 pages",
// type a page and press Enter) and the previous / next chevrons, between 0.5px rules. Values
// from the --pagination-* tokens.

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
  "border-(--pagination-border) text-(--pagination-accent) flex h-full cursor-pointer items-center border-l-[0.5px] px-9 disabled:cursor-not-allowed disabled:opacity-35 focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-(--link-focus-ring) last:rounded-r-full";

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
  const go = (p: number) => onPageChange(Math.min(Math.max(1, p), Math.max(1, pageCount)));

  return (
    <nav
      aria-label={pageLabel}
      className={cx(
        "h-(--pagination-height) border-(--pagination-border) text-(--pagination-fg) flex items-center justify-between rounded-full border-[0.5px] pl-6",
        className,
      )}
    >
      <p role="status" className="m-0 text-sm leading-[21px]">
        {summary}
      </p>
      <div className="flex h-full items-center">
        <div className="border-(--pagination-border) flex h-full items-center gap-2.5 border-l-[0.5px] px-5 text-xs">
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
              if (e.key === "Enter" && draft) go(Number(draft));
            }}
            className="border-(--pagination-accent) text-(--pagination-accent) focus-visible:outline-(--link-focus-ring) size-[30px] rounded-md border text-center text-xs outline-none focus-visible:outline-2 focus-visible:outline-offset-2"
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
          <Chevron direction="left" className="size-4" />
        </button>
        <button
          type="button"
          aria-label={nextLabel}
          disabled={page >= pageCount}
          onClick={() => go(page + 1)}
          className={NAV}
        >
          <Chevron direction="right" className="size-4" />
        </button>
      </div>
    </nav>
  );
}
