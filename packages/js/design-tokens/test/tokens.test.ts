// Author: Mehzabeen Malik
//
// Compiles tokens.css with the real Tailwind compiler and checks that the
// tokens produce the utilities and values the Figma design system specifies.

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "@tailwindcss/node";
import { beforeAll, describe, expect, it } from "vitest";

const here = dirname(fileURLToPath(import.meta.url));
const tokensPath = resolve(here, "../src/tokens.css");
const tokensCss = readFileSync(tokensPath, "utf-8");

async function build(candidates: string[]): Promise<string> {
  const compiler = await compile(`@import "tailwindcss";\n@import "../src/tokens.css";`, {
    base: here,
    onDependency: () => {},
  });
  return compiler.build(candidates);
}

/** The body of the first rule whose selector is exactly `.${cls}`. */
function rule(css: string, cls: string): string {
  const escaped = cls.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = new RegExp(`\\.${escaped}\\s*\\{([\\s\\S]*?)\\n  \\}`).exec(css);
  if (!match) throw new Error(`no rule for .${cls}`);
  return match[1];
}

describe("tokens.css", () => {
  let css: string;

  beforeAll(async () => {
    css = await build([
      "bg-mck-navy-100",
      "text-content-link",
      "border-border-default",
      "type-h1",
      "type-body-m",
      "type-eyebrow-s",
      "max-w-content",
      "rounded-pill",
      "page-grid",
      "page-container",
      "bg-gradient-navy",
      // Tailwind defaults the app still uses must keep their meaning.
      "bg-gray-100",
      "text-xs",
    ]);
  });

  it("defines every custom property it references", () => {
    const defined = new Set([...tokensCss.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
    const referenced = [...tokensCss.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]);
    const missing = [...new Set(referenced)].filter((name) => !defined.has(name));
    expect(missing).toEqual([]);
  });

  it("emits the full primitive palette, used or not", () => {
    expect(css).toContain("--color-mck-navy-100: #143359");
    expect(css).toContain("--color-mck-teal-10: #f1f9f3");
    expect(css).toContain("--color-mck-black: #1e1e1e");
  });

  it("generates color utilities from primitives and semantic roles", () => {
    expect(rule(css, "bg-mck-navy-100")).toContain("background-color: var(--color-mck-navy-100)");
    expect(rule(css, "text-content-link")).toContain("color: var(--color-content-link)");
    expect(css).toContain("--color-content-link: var(--color-mck-blue-100)");
  });

  it("leaves Tailwind's default palette and type scale alone", () => {
    // Figma's Gray · 100 is #333333 but lives under mck-, so gray-100 stays near-white.
    expect(rule(css, "bg-gray-100")).toContain("var(--color-gray-100)");
    expect(css).toMatch(/--color-gray-100: oklch\(96\.7%/);
    expect(css).toContain("--text-xs: 0.75rem");
  });

  it("switches headings from the mobile to the desktop ramp at lg", () => {
    const h1 = rule(css, "type-h1");
    expect(h1).toContain("font-size: var(--text-heading-1-mobile)");
    expect(h1).toContain("@media (width >= 64rem)");
    expect(h1).toContain("font-size: var(--text-heading-1)");
    expect(css).toContain("--text-heading-1: 3.5rem");
    expect(css).toContain("--text-heading-1-mobile: 2.5rem");
  });

  it("makes eyebrows uppercase with Figma's tracking", () => {
    const eyebrow = rule(css, "type-eyebrow-s");
    expect(eyebrow).toContain("text-transform: uppercase");
    expect(eyebrow).toContain("var(--text-eyebrow-s--letter-spacing)");
    expect(css).toContain("--text-eyebrow-s--letter-spacing: 0.09375rem");
  });

  it("builds the 4 → 12 column page grid and the 1224px content width", () => {
    const grid = rule(css, "page-grid");
    expect(grid).toContain("repeat(var(--grid-columns-mobile), minmax(0, 1fr))");
    expect(grid).toContain("repeat(var(--grid-columns-desktop), minmax(0, 1fr))");
    expect(css).toContain("--container-content: 76.5rem");
    expect(rule(css, "max-w-content")).toContain("max-width: var(--container-content)");
  });
});
