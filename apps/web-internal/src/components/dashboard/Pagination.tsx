import { ChevronLeftIcon, ChevronRightIcon } from "./icons";

// Source: Figma "Table Pagination" (135:47345).

interface PaginationProps {
  page: number;
  pageCount: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
}

export function Pagination({ page, pageCount, pageSize, total, onPageChange }: PaginationProps) {
  const first = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);
  const atStart = page <= 1;
  const atEnd = page >= pageCount;
  const navButton =
    "flex h-full cursor-pointer items-center px-[38px] text-lg text-primary transition-colors duration-150 hover:bg-primary/5 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent";

  return (
    <nav
      aria-label="Pagination"
      className="flex h-14 items-center justify-between overflow-hidden rounded-[60px] border-[0.5px] border-primary/25 bg-white pl-6"
    >
      <p aria-live="polite" className="text-sm leading-[21px] text-slate">
        Showing {first}-{last} of {total} assigned cases
      </p>
      <div className="flex h-full items-center">
        <div className="flex h-full items-center gap-2.5 border-x-[0.5px] border-primary/25 px-5">
          <span
            aria-current="page"
            className="flex size-[30px] items-center justify-center rounded-md border border-primary text-xs tracking-[0.12px] text-primary"
          >
            {page}
          </span>
          <span className="whitespace-nowrap text-xs tracking-[0.12px] text-slate">
            of {pageCount} pages
          </span>
        </div>
        <button
          type="button"
          aria-label="Previous page"
          disabled={atStart}
          onClick={() => onPageChange(page - 1)}
          className={navButton}
        >
          <ChevronLeftIcon className="size-[18px]" />
        </button>
        <button
          type="button"
          aria-label="Next page"
          disabled={atEnd}
          onClick={() => onPageChange(page + 1)}
          className={`${navButton} border-l-[0.5px] border-primary/25`}
        >
          <ChevronRightIcon className="size-[18px]" />
        </button>
      </div>
    </nav>
  );
}
