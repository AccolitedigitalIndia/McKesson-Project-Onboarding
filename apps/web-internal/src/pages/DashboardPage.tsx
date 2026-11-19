import { useEffect, useMemo, useRef, useState } from "react";
import { AccountCards } from "../components/dashboard/AccountCards";
import { AccountToolbar, type AccountView } from "../components/dashboard/AccountToolbar";
import { AccountsTable } from "../components/dashboard/AccountsTable";
import { DashboardHero } from "../components/dashboard/DashboardHero";
import { Pagination } from "../components/dashboard/Pagination";
import { InternalTopNav } from "../components/InternalTopNav";
import {
  EMPTY_FILTERS,
  filterAccounts,
  nextSort,
  PAGE_SIZE,
  sortAccounts,
  type AccountFilters,
  type SortKey,
  type SortState,
} from "../lib/accountList";
import {
  MOCK_ACCOUNTS,
  MOCK_SUMMARY,
  MOCK_USER,
  type Account,
  type SlaStatus,
  type Team,
} from "../lib/mockDashboardData";

// Command Center landing page. Figma: "UI - Dashboard" frames 135:46831 (table
// view) and 146:51523 (card view).

const dateFormat = new Intl.DateTimeFormat("en-US", {
  weekday: "long",
  year: "numeric",
  month: "long",
  day: "numeric",
});

export function DashboardPage() {
  const [view, setView] = useState<AccountView>("table");
  const [filters, setFilters] = useState<AccountFilters>(EMPTY_FILTERS);
  const [sort, setSort] = useState<SortState | null>(null);
  const [page, setPage] = useState(1);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const scrollPending = useRef(false);

  const filtered = useMemo(
    () => sortAccounts(filterAccounts(MOCK_ACCOUNTS, filters), sort),
    [filters, sort],
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const visible = useMemo(
    () => filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE),
    [filtered, safePage],
  );

  // After a hero shortcut applies a filter, bring the list into view.
  useEffect(() => {
    if (scrollPending.current) {
      scrollPending.current = false;
      listRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [filters]);

  function changeFilters(next: AccountFilters) {
    setFilters(next);
    setPage(1);
    setExpandedId(null);
  }

  function applyHeroFilter(next: Partial<AccountFilters>) {
    scrollPending.current = true;
    changeFilters({ ...EMPTY_FILTERS, ...next });
  }

  function changeSort(key: SortKey) {
    setSort((current) => nextSort(current, key));
    setPage(1);
  }

  function changePage(next: number) {
    setPage(next);
    setExpandedId(null);
  }

  function toggle(id: string) {
    setExpandedId((current) => (current === id ? null : id));
  }

  function open(account: Account) {
    setExpandedId(account.id);
  }

  return (
    <div className="flex min-h-screen flex-col bg-white">
      <InternalTopNav />
      <main className="flex-1">
        <DashboardHero
          user={MOCK_USER}
          summary={MOCK_SUMMARY}
          dateLabel={dateFormat.format(new Date())}
          onFilterSla={(sla: SlaStatus) => applyHeroFilter({ sla })}
          onFilterTeam={(team: Team) => applyHeroFilter({ team })}
        />

        <section
          ref={listRef}
          aria-label="Assigned accounts"
          className="relative -mt-14 scroll-mt-4 rounded-tl-[120px] bg-white pb-16 pt-14"
        >
          <div className="mx-auto flex max-w-[1400px] flex-col gap-6 px-6 lg:px-20">
            <AccountToolbar
              filters={filters}
              onFiltersChange={changeFilters}
              view={view}
              onViewChange={setView}
            />

            {view === "table" ? (
              <AccountsTable
                accounts={visible}
                sort={sort}
                onSort={changeSort}
                expandedId={expandedId}
                onToggle={toggle}
                onOpen={open}
              />
            ) : (
              <AccountCards
                accounts={visible}
                sort={sort}
                onSort={changeSort}
                selectedId={expandedId}
                onSelect={setExpandedId}
                onOpen={open}
              />
            )}

            <Pagination
              page={safePage}
              pageCount={pageCount}
              pageSize={PAGE_SIZE}
              total={filtered.length}
              onPageChange={changePage}
            />
          </div>
        </section>
      </main>
    </div>
  );
}
