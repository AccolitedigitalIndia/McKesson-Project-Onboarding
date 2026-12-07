import {
  Button,
  FilterChip,
  FilterGlyph,
  SearchField,
  SegmentedControl,
  TextButton,
} from "@onboard/ui";
import { useEffect, useRef, useState } from "react";
import { QUEUE } from "../../content/queueCopy";
import { chipLabel } from "./filters";
import { activeFilters, filterCount, type QueueFilters, type QueueView } from "./search";

interface QueueToolbarProps {
  filters: QueueFilters;
  search: string;
  view: QueueView;
  ageLabel: string;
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
}

export function QueueToolbar({
  filters,
  search,
  view,
  ageLabel,
  showingArchived,
  onOpenFilters,
  onSearch,
  onView,
  onRemove,
  onLeaveArchive,
  onClear,
  canFilter,
}: QueueToolbarProps) {
  const active = activeFilters(filters);
  // Typing stays local; the URL (and the filtered rows) follow 250ms after the last key.
  const [text, setText] = useState(search);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => setText(search), [search]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const onType = (value: string) => {
    setText(value);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => onSearch(value), 250);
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
                {chipLabel(k, value, ageLabel)}
              </FilterChip>
            ));
          })}
          <TextButton onClick={onClear}>{QUEUE.clearAll}</TextButton>
        </div>
      )}
    </div>
  );
}
