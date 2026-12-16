import type { QueueCase } from "@mckesson/api-types";
import { AccordionSection, Button, CheckboxGroup, Drawer, RadioList } from "@mckesson/ui";
import { useEffect, useRef, useState } from "react";
import { FILTERS } from "../../content/queueCopy";
import { applyFilters, filterGroups, type StatusContext } from "./filters";
import type { ListFilterKey, QueueFilters } from "./search";

// The "Filter By" drawer (Figma "UI – Dashboard" Filters, 2237:37291 / 2237:38610): one
// collapsible section per filter, check boxes inside (any chosen value matches), a count next
// to a section's title when something is chosen. Choices are staged: nothing changes on the page
// until "View Results". For a role with an Archived view, a Show section switches between open
// and archived cases.

type Ctx = StatusContext & { hasOwner: boolean; hasBlocker: boolean; ageLabel: string };

interface FilterDrawerProps {
  open: boolean;
  onClose: () => void;
  /** The cases of the current tab, before filters. */
  base: QueueCase[];
  /** The archived cases, when this role has them. */
  archived?: QueueCase[];
  showingArchived: boolean;
  ctx: Ctx;
  archivedCtx?: Ctx;
  filters: QueueFilters;
  onApply: (filters: QueueFilters, showArchived: boolean) => void;
}

export function FilterDrawer({
  open,
  onClose,
  base,
  archived,
  showingArchived,
  ctx,
  archivedCtx,
  filters,
  onApply,
}: FilterDrawerProps) {
  const [draft, setDraft] = useState<QueueFilters>(filters);
  const [archive, setArchive] = useState(showingArchived);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  // Start from the page's filters each time the drawer opens, and only then: a background
  // refresh of the queue must not wipe choices the user has not applied yet. Sections that
  // already have choices start open.
  const applied = useRef({ filters, showingArchived });
  applied.current = { filters, showingArchived };
  useEffect(() => {
    if (!open) return;
    const f = applied.current.filters;
    setDraft(f);
    setArchive(applied.current.showingArchived);
    setExpanded(
      new Set(
        Object.entries(f)
          .filter(([, v]) => Array.isArray(v) && v.length)
          .map(([k]) => k),
      ),
    );
  }, [open]);

  const list = archive && archived ? archived : base;
  const c = archive && archivedCtx ? archivedCtx : ctx;
  const groups = filterGroups(list, { ...c, ageLabel: c.ageLabel });
  const count = applyFilters(list, draft, c).length;
  const toggle = (key: string) =>
    setExpanded((s) => {
      const next = new Set(s);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const setValues = (key: ListFilterKey, values: string[]) =>
    setDraft((d) => ({ ...d, [key]: values.length ? values : undefined }));

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={FILTERS.title}
      footer={
        <>
          <Button className="flex-1" disabled={!count} onClick={() => onApply(draft, archive)}>
            {count ? FILTERS.viewResults : FILTERS.noMatches}
          </Button>
          <Button
            variant="secondary"
            className="flex-1"
            onClick={() => {
              setDraft({});
              setArchive(false);
            }}
          >
            {FILTERS.clear}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3.5">
        {archived && (
          <AccordionSection
            title={FILTERS.show}
            open={expanded.has("show")}
            onToggle={() => toggle("show")}
            count={archive ? 1 : undefined}
          >
            <RadioList
              legend={<span className="sr-only">{FILTERS.show}</span>}
              name="qd-show"
              divider={false}
              value={archive ? "archived" : "open"}
              onChange={(v) => {
                setArchive(v === "archived");
                setDraft({});
              }}
              options={[
                { value: "open", label: FILTERS.showOpen },
                { value: "archived", label: FILTERS.showArchived(archived.length) },
              ]}
            />
          </AccordionSection>
        )}
        {groups.map((g) => {
          const values = (draft[g.key] ?? []) as string[];
          return (
            <AccordionSection
              key={g.key}
              title={g.legend}
              count={values.length || undefined}
              open={expanded.has(g.key)}
              onToggle={() => toggle(g.key)}
            >
              <CheckboxGroup
                legend={g.legend}
                allLabel={g.allLabel}
                values={values}
                onChange={(v) => setValues(g.key, v)}
                options={g.options}
              />
            </AccordionSection>
          );
        })}
      </div>
    </Drawer>
  );
}
