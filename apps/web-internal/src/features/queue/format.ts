// Formatting for the queue: compact money, dates, days.

const DATE = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

const LONG_DATE = new Intl.DateTimeFormat("en-US", {
  weekday: "long",
  month: "long",
  day: "numeric",
  year: "numeric",
});

const TIME = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });

/** $1.2M / $850K, as the prototype shows pipeline value. */
export function money(value: number): string {
  return value >= 1e6 ? `$${+(value / 1e6).toFixed(1)}M` : `$${Math.round(value / 1e3)}K`;
}

/** $1,200,000 */
export function fullMoney(value: number): string {
  return `$${Math.round(value).toLocaleString("en-US")}`;
}

/** "2026-12-04" -> "Dec 4, 2026" */
export function isoDate(iso: string): string {
  return DATE.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
}

export function longDate(d: Date): string {
  return LONG_DATE.format(d);
}

export function clockTime(iso: string): string {
  return TIME.format(new Date(iso));
}

/** Days in a queue: "<1d", "6d". */
export function days(n: number): string {
  return n <= 0 ? "<1d" : `${n}d`;
}

/** Whole days from today (UTC) to an ISO date; negative when it has passed. */
export function daysFromToday(iso: string, today: Date = new Date()): number {
  const start = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
  return Math.round((Date.parse(`${iso.slice(0, 10)}T00:00:00Z`) - start) / 864e5);
}

export function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** A day and a time of day: "Dec 4, 2:15 PM". */
export function dateTime(iso: string): string {
  const day = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(
    new Date(iso),
  );
  return `${day}, ${clockTime(iso)}`;
}
