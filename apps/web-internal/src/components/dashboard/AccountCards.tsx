import { formatGoLiveShort, type SortKey, type SortState } from "../../lib/accountList";
import type { Account } from "../../lib/mockDashboardData";
import { AccountDetail } from "./AccountDetail";
import { ArrowRightIcon } from "./icons";
import { SORT_COLUMNS, SortButton } from "./SortHeader";
import { PriorityBadge, ProgressBar, SlaPill } from "./StatusBadges";

// Source: Figma "Cards" grid (146:52271): sort strip, three-up account cards
// (title, go-live / priority / SLA, progress) and the selected account's detail
// panel beneath the grid.

interface AccountCardsProps {
  accounts: Account[];
  sort: SortState | null;
  onSort: (key: SortKey) => void;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onOpen: (account: Account) => void;
}

export function AccountCards({
  accounts,
  sort,
  onSort,
  selectedId,
  onSelect,
  onOpen,
}: AccountCardsProps) {
  const selected = accounts.find((a) => a.id === selectedId) ?? null;

  return (
    <div className="flex flex-col gap-6">
      <div
        role="group"
        aria-label="Sort accounts"
        className="flex flex-wrap items-center gap-x-10 gap-y-1 rounded-[12px] bg-tint-blue px-5 py-2"
      >
        {SORT_COLUMNS.map((col) => (
          <SortButton key={col.key} sortKey={col.key} label={col.label} sort={sort} onSort={onSort} />
        ))}
      </div>

      {accounts.length === 0 ? (
        <p className="py-12 text-center text-sm text-text-secondary">
          No accounts match the current filters.
        </p>
      ) : (
        <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {accounts.map((account) => {
            const isSelected = account.id === selectedId;
            return (
              <li key={account.id}>
                <article
                  className={`flex h-full flex-col rounded-[12px] border border-primary/25 transition-colors duration-150 ${
                    isSelected
                      ? "bg-tint-blue"
                      : "bg-white"
                  }`}
                >
                  <div className="flex items-start justify-between gap-3 px-[15px] pt-[15px]">
                    <h3 className="text-lg font-medium leading-6 text-slate">{account.practice}</h3>
                    <button
                      type="button"
                      aria-expanded={isSelected}
                      aria-label={`${isSelected ? "Hide" : "Show"} details for ${account.practice}`}
                      onClick={() => onSelect(isSelected ? null : account.id)}
                      className="flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-full border border-primary bg-white text-primary transition-colors duration-150 hover:bg-primary/10"
                    >
                      <ArrowRightIcon className="size-3.5" />
                    </button>
                  </div>

                  <div className="mb-4 mt-4 flex items-start justify-between gap-3 px-[15px] text-sm">
                    <div className="flex flex-col gap-2">
                      <span className="font-medium leading-[21px] text-[#4e4e4e]/75">
                        Estimated Go-Live:
                      </span>
                      <span className="font-semibold leading-6 text-slate">
                        {formatGoLiveShort(account.goLive)}
                      </span>
                    </div>
                    <div className="flex flex-col gap-1">
                      <span className="font-medium leading-[21px] text-[#4e4e4e]/75">Priority</span>
                      <PriorityBadge priority={account.priority} />
                    </div>
                    <div className="flex flex-col gap-1">
                      <span className="font-medium leading-[21px] text-[#4e4e4e]/75">SLA</span>
                      <SlaPill status={account.sla} />
                    </div>
                  </div>

                  <div className="mx-[15px] mb-[18px] mt-auto flex flex-col gap-2 border-t-[0.5px] border-primary/25 pt-3">
                    <div className="flex items-center justify-between text-sm leading-[21px]">
                      <span className="text-[#4e4e4e]/75">Progress</span>
                      <span className="text-slate">{account.progress}%</span>
                    </div>
                    <ProgressBar percent={account.progress} label={`${account.practice} progress`} />
                    {account.blocker && (
                      <p className="text-xs leading-[18px] text-[#4e4e4e]">
                        <span className="font-semibold text-slate">{account.blockerTeam}:</span>{" "}
                        {account.blocker}
                      </p>
                    )}
                    <button
                      type="button"
                      onClick={() => onOpen(account)}
                      className="mt-1 w-fit cursor-pointer text-xs font-medium text-primary hover:underline"
                    >
                      Next: {account.nextAction}
                    </button>
                  </div>
                </article>
              </li>
            );
          })}
        </ul>
      )}

      {selected && (
        <div className="overflow-hidden rounded-[12px] border-[0.5px] border-primary/25">
          <AccountDetail account={selected} onCollapse={() => onSelect(null)} />
        </div>
      )}
    </div>
  );
}
