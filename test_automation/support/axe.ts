import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { type Page } from "@playwright/test";

// An axe-core scan of the page as it is, with the WCAG 2.0/2.1 A and AA rules.
const AXE = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

export interface Violation {
  id: string;
  impact: string | null;
  nodes: number;
  target: unknown;
}

export async function axeViolations(page: Page): Promise<Violation[]> {
  await page.addScriptTag({ content: AXE });
  return page.evaluate(async (tags) => {
    const w = window as unknown as {
      axe: { run: (ctx: Document, opts: unknown) => Promise<{ violations: any[] }> };
    };
    const res = await w.axe.run(document, { runOnly: { type: "tag", values: tags } });
    return res.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.length,
      target: v.nodes[0]?.target,
    }));
  }, WCAG);
}

/** Serious and critical violations, leaving out colour contrast (checked on its own). */
export const seriousNotContrast = (vs: Violation[]) =>
  vs.filter((v) => (v.impact === "serious" || v.impact === "critical") && v.id !== "color-contrast");

export const contrastOnly = (vs: Violation[]) => vs.filter((v) => v.id === "color-contrast");
