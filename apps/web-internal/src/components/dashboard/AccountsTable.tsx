import { Fragment } from "react";
import { formatGoLive, type SortKey, type SortState } from "../../lib/accountList";
import type { Account } from "../../lib/mockDashboardData";
import { AccountDetail } from "./AccountDetail";
import { ArrowRightIcon, ChevronDownIcon } from "./icons";
import { ariaSort, SORT_COLUMNS, SortButton } from "./SortHeader";
import { PriorityBadge, ProgressBar, SlaPill } from "./StatusBadges";

// Source: Figma "option 4" table (135:46923): light-blue header row, 64px data
// rows, expandable detail row, cobalt arrow button per row.

// expand | practice | priority | progress | SLA | top blockers | go-live | action
const GRID =
  "grid grid-cols-[32px_minmax(160px,1.4fr)_90px_80px_120px_minmax(180px,1.6fr)_90px_28px] items-center gap-x-6";

interface AccountsTableProps {
  accounts: Account[];
  sort: SortState | null;
  onSort: (key: SortKey) => void;
  expandedId: string | null;
  onToggle: (id: string) => void;
  onOpen: (account: Account) => void;
}

export function AccountsTable({
  accounts,
  sort,
  onSort,
  expandedId,
  onToggle,
  onOpen,
}: AccountsTableProps) {
  return (
    <div className="overflow-hidden rounded-[12px] border-[0.5px] border-primary/25 bg-white">
      <div className="overflow-x-auto">
        <div role="table" aria-label="Assigned onboarding accounts" className="min-w-[960px]">
          <div role="rowgroup">
            <div
              role="row"
              className={`${GRID} border-b-[0.5px] border-primary/25 bg-tint-blue px-5 py-2`}
            >
              {SORT_COLUMNS.map((col, i) => (
                <Fragment key={col.key}>
                  {i === 0 && <span role="presentation" />}
                  <div role="columnheader" aria-sort={ariaSort(sort, col.key)}>
                    <SortButton sortKey={col.key} label={col.label} sort={sort} onSort={onSort} />
                  </div>
                </Fragment>
              ))}
              <span role="columnheader" className="sr-only">
                Actions
              </span>
            </div>
          </div>

          <div role="rowgroup">
            {accounts.length === 0 && (
              <p role="row" className="px-5 py-12 text-center text-sm text-text-secondary">
                No accounts match the current filters.
              </p>
            )}
            {accounts.map((account) => {
              const expanded = expandedId === account.id;
              return (
                <Fragment key={account.id}>
                  {!expanded && (
                    <div
                      role="row"
                      className={`${GRID} border-b-[0.5px] border-primary/25 bg-white py-3 pl-3 pr-4`}
                    >
                      <div role="cell">
                        <button
                          type="button"
                          aria-expanded={false}
                          aria-label={`Expand ${account.practice}`}
                          onClick={() => onToggle(account.id)}
                          className="flex size-8 cursor-pointer items-center justify-center rounded-lg bg-tint-blue text-primary transition-colors duration-150 hover:bg-primary/15"
                        >
                          <ChevronDownIcon className="size-3.5" />
                        </button>
                      </div>
                      <div role="cell" className="py-2 text-xs font-semibold leading-[14px] text-slate">
                        {account.practice}
                      </div>
                      <div role="cell">
                        <PriorityBadge priority={account.priority} />
                      </div>
                      <div role="cell" className="flex flex-col gap-0.5">
                        <ProgressBar percent={account.progress} label={`${account.practice} progress`} />
                        <span className="text-xs font-medium leading-5 text-slate">
                          {account.progress}%
                        </span>
                      </div>
                      <div role="cell">
                        <SlaPill status={account.sla} />
                      </div>
                      <div role="cell" className="text-xs font-medium leading-[18px] text-[#4e4e4e]">
                        {account.blocker ?? "-"}
                      </div>
                      <div role="cell" className="text-xs font-medium leading-5 text-slate">
                        {formatGoLive(account.goLive)}
                      </div>
                      <div role="cell" className="flex justify-end">
                        <button
                          type="button"
                          aria-label={`${account.nextAction}: ${account.practice}`}
                          title={account.nextAction}
                          onClick={() => onOpen(account)}
                          className="flex size-7 cursor-pointer items-center justify-center rounded-full border border-primary bg-white text-primary transition-colors duration-150 hover:bg-primary/10"
                        >
                          <ArrowRightIcon className="size-3.5" />
                        </button>
                      </div>
                    </div>
                  )}
                  {expanded && (
                    <div role="row" className="border-b-[0.5px] border-primary/25">
                      <div role="cell">
                        <AccountDetail account={account} onCollapse={() => onToggle(account.id)} />
                      </div>
                    </div>
                  )}
                </Fragment>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
