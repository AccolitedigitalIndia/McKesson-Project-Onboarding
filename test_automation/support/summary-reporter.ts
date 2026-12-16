import { mkdirSync, writeFileSync } from "node:fs";
import type {
  FullConfig,
  FullResult,
  Reporter,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";

// A short summary at the end of every run, with no extra command: printed to the console and
// written to test-output/summary.md. It answers the questions that come after a run:
//
//   - what passed, failed or was skipped, per ticket (the "[MPL349-TC-12]" tags in the titles)
//   - which known defects are still open (the test failed as expected) and which look FIXED (the
//     test was expected to fail and passed: set E2E_FIXED=<key> and remove the knownDefect call)
//   - why tests were skipped, grouped by reason, so a switch that is off is easy to see
//
// Passwords, codes and addresses never appear: only titles, tags, Jira keys and skip reasons.
// The full per-case workbook report is still `npm run report:tc` (support/tc-report.ts).

type Outcome = "passed" | "failed" | "skipped" | "flaky" | "open-defect" | "fixed-defect";

interface Row {
  title: string;
  tickets: string[];
  defect?: string;
  outcome: Outcome;
  skipReason?: string;
}

const TAG = /\[(MPL\d+)-/g;
const KEY = /\bMPL-\d+\b/;

function rowOf(test: TestCase, result: TestResult): Row {
  const tickets = [...new Set([...test.title.matchAll(TAG)].map((m) => m[1]!))];
  const expectedFail = test.annotations.find((a) => a.type === "fail");
  const defect = expectedFail?.description?.match(KEY)?.[0];
  const outcomeOf = test.outcome();
  let outcome: Outcome;
  if (outcomeOf === "skipped") outcome = "skipped";
  else if (outcomeOf === "flaky") outcome = "flaky";
  else if (test.expectedStatus === "failed") {
    // Expected to fail: failing is the open defect; passing means somebody fixed it.
    outcome = result.status === "passed" ? "fixed-defect" : "open-defect";
  } else outcome = outcomeOf === "unexpected" ? "failed" : "passed";
  const skipReason =
    outcome === "skipped"
      ? test.annotations.find((a) => a.type === "skip" || a.type === "fixme")?.description ||
        "no reason given"
      : undefined;
  return { title: test.title, tickets, defect, outcome, skipReason };
}

class SummaryReporter implements Reporter {
  private rows = new Map<string, Row>();
  private started = Date.now();

  onBegin(_config: FullConfig): void {
    this.started = Date.now();
  }

  onTestEnd(test: TestCase, result: TestResult): void {
    // A retry replaces the earlier attempt: the last one decides.
    this.rows.set(test.id, rowOf(test, result));
  }

  onEnd(result: FullResult): void {
    const rows = [...this.rows.values()];
    if (rows.length === 0) return; // a --list run, or nothing matched: no summary to write
    const count = (o: Outcome, list = rows) => list.filter((r) => r.outcome === o).length;
    const seconds = Math.round((Date.now() - this.started) / 1000);

    const lines: string[] = [];
    lines.push(`# Run summary (${result.status}, ${seconds} s)`, "");
    lines.push(
      `${rows.length} tests: ${count("passed")} passed, ${count("failed")} failed, ` +
        `${count("flaky")} flaky, ${count("skipped")} skipped, ` +
        `${count("open-defect")} open defects (failed as expected), ${count("fixed-defect")} defects look fixed.`,
      "",
    );

    const failed = rows.filter((r) => r.outcome === "failed");
    if (failed.length) {
      lines.push("## Failed", "", ...failed.map((r) => `- ${r.title}`), "");
    }

    const fixed = rows.filter((r) => r.outcome === "fixed-defect");
    if (fixed.length) {
      lines.push(
        "## Defects that look fixed",
        "",
        "These tests were expected to fail and passed. Check on the target, then set E2E_FIXED=<key> and remove the knownDefect call from the spec.",
        "",
        ...fixed.map((r) => `- ${r.defect ?? "(no key)"}: ${r.title}`),
        "",
      );
    }

    const open = rows.filter((r) => r.outcome === "open-defect");
    if (open.length) {
      const byKey = new Map<string, number>();
      for (const r of open) byKey.set(r.defect ?? "(no key)", (byKey.get(r.defect ?? "(no key)") ?? 0) + 1);
      lines.push(
        "## Open defects (failed as expected)",
        "",
        ...[...byKey].sort().map(([k, n]) => `- ${k}: ${n} test${n === 1 ? "" : "s"}`),
        "",
      );
    }

    const tickets = new Map<string, Record<Outcome, number>>();
    for (const r of rows) {
      for (const t of r.tickets) {
        const entry =
          tickets.get(t) ??
          ({ passed: 0, failed: 0, skipped: 0, flaky: 0, "open-defect": 0, "fixed-defect": 0 } as Record<Outcome, number>);
        entry[r.outcome]++;
        tickets.set(t, entry);
      }
    }
    if (tickets.size) {
      lines.push("## By ticket", "", "| Ticket | Passed | Failed | Skipped | Open defect | Fixed defect |", "| --- | --- | --- | --- | --- | --- |");
      for (const [t, e] of [...tickets].sort()) {
        lines.push(`| ${t} | ${e.passed + e.flaky} | ${e.failed} | ${e.skipped} | ${e["open-defect"]} | ${e["fixed-defect"]} |`);
      }
      lines.push("");
    }

    const reasons = new Map<string, number>();
    for (const r of rows) {
      if (r.skipReason) reasons.set(r.skipReason, (reasons.get(r.skipReason) ?? 0) + 1);
    }
    if (reasons.size) {
      lines.push("## Why tests were skipped", "");
      for (const [reason, n] of [...reasons].sort((a, b) => b[1] - a[1])) {
        lines.push(`- ${n} × ${reason}`);
      }
      lines.push("");
    }

    const out = lines.join("\n");
    try {
      mkdirSync("test-output", { recursive: true });
      writeFileSync("test-output/summary.md", out);
    } catch {
      // the console copy below is enough
    }
    console.log(`\n${out}\n(also in test-output/summary.md)`);
  }

  printsToStdio(): boolean {
    return false;
  }
}

export default SummaryReporter;
