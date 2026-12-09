import { mkdirSync, readFileSync, writeFileSync } from "node:fs";

// Results by test case, straight from a Playwright run: no Excel file to fill in.
//
//   PLAYWRIGHT_JSON_OUTPUT_NAME=test-output/results.json npx playwright test tests/ui/password-recovery.spec.ts --reporter=list,json
//   (a plain `npx playwright test` with no --reporter writes it too: the config has the json reporter)
//   npm run report:tc -- MPL349 1-38                            (ticket, then the workbook's case numbers)
//   RESULTS_JSON=test-output/results.json,test-output/results-local.json npm run report:tc -- MPL348 1-25
//
// A test belongs to a workbook case when its title holds a tag such as
// "[MPL349-TC-12]" or "[MPL349-TC-02, 03, 12]". The report lists every case of the workbook, so a
// case with no automated test shows as "Not automated". Written to test-output/tc-<ticket>.md.

type Spec = {
  title: string;
  tests: { expectedStatus: string; status: string; annotations?: { type: string }[] }[];
};
type Suite = { specs?: Spec[]; suites?: Suite[] };

const [ticket = "MPL349", range = "1-38"] = process.argv.slice(2);
const [from, to] = range.split("-").map(Number) as [number, number];
const file = process.env.RESULTS_JSON ?? "test-output/results.json";

function specs(s: Suite): Spec[] {
  return [...(s.specs ?? []), ...(s.suites ?? []).flatMap(specs)];
}

// RESULTS_JSON may list several run files, separated by commas (a QA run and a local run).
const suites = file
  .split(",")
  .flatMap((f) => (JSON.parse(readFileSync(f.trim(), "utf8")) as { suites: Suite[] }).suites);
const tag = new RegExp(`\\[${ticket}-TC-([\\d, ]+)\\]\\s*`);
const rank = [
  "Fail",
  "Known defect (expected failure)",
  "Pass",
  "Skipped (waiting)",
  "Not automated",
];
const byCase = new Map<number, { result: string; tests: string[] }>();

function outcome(t: Spec["tests"][number]): string {
  if (t.status === "skipped") return "Skipped (waiting)";
  if (t.status === "unexpected") return "Fail";
  if (t.status === "expected" && t.expectedStatus === "failed")
    return "Known defect (expected failure)";
  return "Pass";
}

for (const spec of suites.flatMap(specs)) {
  const m = spec.title.match(tag);
  if (!m) continue;
  const ids = m[1]!.split(",").map((x) => Number(x.trim()));
  const result = spec.tests.map(outcome).sort((a, b) => rank.indexOf(a) - rank.indexOf(b))[0]!;
  for (const id of ids) {
    const cur = byCase.get(id) ?? { result: "Not automated", tests: [] };
    if (rank.indexOf(result) < rank.indexOf(cur.result)) cur.result = result;
    cur.tests.push(spec.title.replace(/\[[A-Z]+\d+-TC-[\d, ]+\]\s*/g, "").trim());
    byCase.set(id, cur);
  }
}

const lines = [
  `# ${ticket} results by test case`,
  "",
  `Source: ${file}`,
  "",
  "| Case | Result | Tests |",
  "|---|---|---|",
];
const totals = new Map<string, number>();
for (let id = from; id <= to; id++) {
  const r = byCase.get(id) ?? { result: "Not automated", tests: [] };
  totals.set(r.result, (totals.get(r.result) ?? 0) + 1);
  lines.push(
    `| ${ticket}-TC-${String(id).padStart(2, "0")} | ${r.result} | ${r.tests.join("; ").slice(0, 140)} |`,
  );
}
lines.push("", "Totals: " + [...totals].map(([k, v]) => `${v} ${k}`).join(", "));
mkdirSync("test-output", { recursive: true });
writeFileSync(`test-output/tc-${ticket}.md`, lines.join("\n") + "\n");
console.log(lines.join("\n"));
