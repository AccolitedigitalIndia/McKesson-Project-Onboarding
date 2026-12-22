import {
  Button,
  FilterChip,
  FilterGlyph,
  SearchField,
  SegmentedControl,
  TextButton,
} from "@mckesson/ui";
import { useEffect, useRef, useState } from "react";
import { QUEUE } from "../../content/queueCopy";
import { chipLabel, type FilterNames } from "./filters";
import { activeFilters, filterCount, type QueueFilters, type QueueView } from "./search";

interface QueueToolbarProps {
  filters: QueueFilters;
  search: string;
  view: QueueView;
  ageLabel: string;
  /** The text of the status, owner and customer filter values (which are keys and ids). */
  names?: FilterNames;
  showingArchived: boolean;
  onOpenFilters: () => void;
  onSearch: (q: string) => void;
  onView: (v: QueueView) => void;
  /** Remove one chosen value (or the hero's flag, which has none). */
  onRemove: (key: keyof QueueFilters, value?: string) => void;
  onLeaveArchive: () => void;
  onClear: () => void;
  /** Incoming has no filters, only search. */
  canFilter: boolean;
  /** Changes whenever the list is changed from outside the search box (tab, role, a reset). */
  resetKey: string;
}

export function QueueToolbar({
  filters,
  search,
  view,
  ageLabel,
  names,
  showingArchived,
  onOpenFilters,
  onSearch,
  onView,
  onRemove,
  onLeaveArchive,
  onClear,
  canFilter,
  resetKey,
}: QueueToolbarProps) {
  const active = activeFilters(filters);
  // Typing stays local; the URL (and the filtered rows) follow 250ms after the last key.
  const [text, setText] = useState(search);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Whatever changes the list from outside (another tab or role, Clear all, Back) drops a search
  // still waiting to be applied, so an abandoned query is never written into the new view.
  // `resetKey` covers the changes that leave the applied search as it was (already empty).
  // The applied search coming back as what this box just sent is only an echo: it must not
  // overwrite what has been typed since.
  const sent = useRef<string | null>(null);
  const lastReset = useRef(resetKey);
  useEffect(() => {
    const echo = sent.current === search && lastReset.current === resetKey;
    sent.current = null;
    lastReset.current = resetKey;
    if (echo) return;
    clearTimeout(timer.current);
    setText(search);
  }, [search, resetKey]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const onType = (value: string) => {
    setText(value);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      sent.current = value;
      onSearch(value);
    }, 250);
  };
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          {canFilter && (
            <Button
              variant="secondary"
              icon={FilterGlyph}
              aria-haspopup="dialog"
              onClick={onOpenFilters}
            >
              {QUEUE.filterBy(filterCount(filters))}
            </Button>
          )}
          <SearchField
            label={QUEUE.searchLabel}
            placeholder={QUEUE.search}
            value={text}
            maxLength={120}
            onChange={(e) => onType(e.target.value)}
            onClear={() => onType("")}
            clearLabel={QUEUE.clearSearch}
          />
        </div>
        <SegmentedControl
          label={QUEUE.viewToggle}
          value={view}
          onChange={onView}
          options={[
            { value: "list", label: QUEUE.viewAsList },
            { value: "cards", label: QUEUE.viewAsCards },
          ]}
        />
      </div>
      {(active.length > 0 || showingArchived) && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {showingArchived && (
            <FilterChip onRemove={onLeaveArchive}>{QUEUE.showingArchived}</FilterChip>
          )}
          {active.flatMap((k) => {
            const v = filters[k];
            const values = Array.isArray(v) ? v : [String(v)];
            return values.map((value) => (
              <FilterChip key={`${k}:${value}`} onRemove={() => onRemove(k, value)}>
                {chipLabel(k, value, ageLabel, names)}
              </FilterChip>
            ));
          })}
          <TextButton onClick={onClear}>{QUEUE.clearAll}</TextButton>
        </div>
      )}
    </div>
  );
}
