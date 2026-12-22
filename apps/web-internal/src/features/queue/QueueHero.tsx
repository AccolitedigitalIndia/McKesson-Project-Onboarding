import { STAFF_ROLE_LABELS, type StaffRole } from "@mckesson/api-types";
import {
  HeroBanner,
  HeroBarRow,
  HeroCard,
  HeroCardSkeleton,
  HeroText,
  HeroTitle,
  HeroCountRow,
  HeroMetric,
  HeroPanel,
  HeroStatusRow,
  SegmentedControl,
  Skeleton,
  Tag,
} from "@mckesson/ui";
import { QUEUE } from "../../content/queueCopy";
import { longDate } from "./format";
import type { FilterApply, HeroModel, QueueRole } from "./roles";

// The dashboard hero (Figma "UI – Dashboard" Hero, 2237:36072), filled from the role's hero model.

interface QueueHeroProps {
  name: string;
  /** The role the page is for, shown as a tag. None: no tag (a person with no role this app
   * knows). */
  role?: StaffRole;
  /** The queue roles this user holds; the switch shows when there is more than one. */
  queueRoles: QueueRole[];
  onRoleChange: (role: QueueRole) => void;
  /** Null while the queue loads (or when there is no queue). */
  hero: HeroModel | null;
  loading?: boolean;
  /** Hide the banner when the first tab is empty. */
  showBanner: boolean;
  onApply: (apply: FilterApply) => void;
}

export function QueueHero({
  name,
  role,
  queueRoles,
  onRoleChange,
  hero,
  loading,
  showBanner,
  onApply,
}: QueueHeroProps) {
  return (
    <HeroPanel label={QUEUE.heroLabel}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <HeroTitle>{QUEUE.welcome(name)}</HeroTitle>
            {role && <Tag variant="onDark">{STAFF_ROLE_LABELS[role]}</Tag>}
          </div>
          {hero && <HeroText tone="sub">{hero.sub}</HeroText>}
          {loading && <Skeleton tone="onDark" className="h-6 w-96 max-w-full" />}
        </div>
        <div className="flex flex-col items-end gap-3">
          <HeroText tone="date">{longDate(new Date())}</HeroText>
          {queueRoles.length > 1 && (
            <SegmentedControl
              tone="onDark"
              label={QUEUE.viewAs}
              value={role as QueueRole}
              onChange={onRoleChange}
              options={queueRoles.map((r) => ({ value: r, label: STAFF_ROLE_LABELS[r] }))}
            />
          )}
        </div>
      </div>

      <div className="mt-10 grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        {loading && [0, 1, 2, 3].map((i) => <HeroCardSkeleton key={i} />)}
        {hero?.cards.map((card) => {
          const body = card.body;
          return (
            <HeroCard key={card.title} title={card.title} info={card.info} footer={card.footer}>
              {body.kind === "metric" && <HeroMetric value={body.value} />}
              {body.kind === "rows" &&
                body.rows.map((row) => {
                  const apply = row.apply;
                  return (
                    <HeroStatusRow
                      key={row.label}
                      tone={row.tone}
                      label={row.label}
                      count={row.count}
                      onSelect={apply ? () => onApply(apply) : undefined}
                    />
                  );
                })}
              {body.kind === "counts" &&
                body.rows.map((row) => {
                  const apply = row.apply;
                  return (
                    <HeroCountRow
                      key={row.label}
                      label={row.label}
                      count={row.count}
                      onSelect={apply ? () => onApply(apply) : undefined}
                    />
                  );
                })}
              {body.kind === "bars" && (
                <div className="flex flex-col gap-1">
                  {body.rows.map((row) => (
                    <HeroBarRow
                      key={row.label}
                      label={row.label}
                      percent={row.percent}
                      value={row.value}
                      suffix="at risk"
                      onSelect={() => onApply(row.apply)}
                    />
                  ))}
                </div>
              )}
            </HeroCard>
          );
        })}
      </div>

      {hero?.banner && showBanner && (
        <HeroBanner
          strong={hero.banner.strong}
          text={hero.banner.text}
          action={
            hero.banner.action && {
              label: hero.banner.action.label,
              onClick: () => hero.banner?.action && onApply(hero.banner.action.apply),
            }
          }
        />
      )}
    </HeroPanel>
  );
}
