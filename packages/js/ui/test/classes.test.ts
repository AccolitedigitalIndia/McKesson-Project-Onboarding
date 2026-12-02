// Author: Mehzabeen Malik
//
// Every class the components use must be a real Tailwind utility once the
// design tokens are loaded. Tailwind silently ignores a class it cannot
// parse, so a typo would otherwise ship as an unstyled button.

import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "@tailwindcss/node";
import { describe, expect, it } from "vitest";
import { buttonClassName, textLinkClassName } from "../src";

const here = dirname(fileURLToPath(import.meta.url));

const CHEVRON_CLASSES = ["size-(--button-icon-size)", "size-(--link-icon-size)", "shrink-0"];

function componentClasses(): string[] {
  const all = [
    buttonClassName({ variant: "primary" }),
    buttonClassName({ variant: "secondary" }),
    buttonClassName({ variant: "tertiary" }),
    textLinkClassName({ variant: "primary" }),
    textLinkClassName({ variant: "secondary" }),
  ].flatMap((classes) => classes.split(/\s+/));
  return [...new Set([...all, ...CHEVRON_CLASSES])];
}

describe("component classes", () => {
  it("all compile to CSS against the design tokens", async () => {
    const compiler = await compile(`@import "tailwindcss";\n@import "../styles.css";`, {
      base: here,
      onDependency: () => {},
    });
    // build() is cumulative, so compare each class against the output before it.
    let previous = compiler.build([]);
    const unknown: string[] = [];
    for (const candidate of componentClasses()) {
      const next = compiler.build([candidate]);
      if (next === previous) unknown.push(candidate);
      previous = next;
    }
    expect(unknown).toEqual([]);
  });
});
