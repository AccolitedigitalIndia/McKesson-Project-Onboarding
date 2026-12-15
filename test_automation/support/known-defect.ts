import { test } from "@playwright/test";

// A test that shows an open defect is written to fail ("expected to fail": the run stays green
// while the defect is open, and goes red as soon as the defect is fixed).
//
// When a fix reaches the target, say so without editing any spec:
//   E2E_FIXED=MPL-1017,MPL-1020   those tests now have to pass
//   E2E_FIXED=all                 every defect is treated as fixed
// Keep it in .env or in the command line; remove the line from the spec when the defect is closed.
const fixed = (process.env.E2E_FIXED ?? "")
  .split(",")
  .map((s) => s.trim().toUpperCase())
  .filter(Boolean);

export const isFixed = (key: string): boolean => fixed.includes("ALL") || fixed.includes(key.toUpperCase());

/**
 * Call at the top of a test that shows the defect `key` (a Jira key, e.g. "MPL-1017").
 * `openWhen` lets a spec keep its own condition (e.g. "until the target has the new web build").
 */
export function knownDefect(key: string, reason: string, openWhen = true): void {
  test.fail(openWhen && !isFixed(key), reason.includes(key) ? reason : `${key}: ${reason}`);
}
