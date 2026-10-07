const dateFormatter = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
});

export function formatDate(isoString: string): string {
  const d = new Date(isoString);
  return isNaN(d.getTime()) ? isoString : dateFormatter.format(d);
}
