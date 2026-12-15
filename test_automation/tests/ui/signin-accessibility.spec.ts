import { knownDefect } from "../../support/known-defect";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { enterEmail, enterPassword } from "../../support/signin";
import { authData, features, SKIP_NO_MOCK_SIGNIN } from "../../support/test-data";

// Accessibility of the sign-in screens (MPL-347 E5-02 AC7): an axe-core scan
// with the WCAG 2.0/2.1 A and AA rules, reflow at 320 px and 200% zoom with
// increased text spacing, autocomplete purposes and a keyboard-only sign-in.
// Screen-reader listening (NVDA, VoiceOver: TC-E502-056/057) stays manual.
// Test case ids in brackets.

const { customer, signin, invites } = authData;
const AXE = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

interface Violation {
  id: string;
  impact: string | null;
  nodes: number;
  target: unknown;
}

async function axeViolations(page: Page): Promise<Violation[]> {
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
const serious = (vs: Violation[]) =>
  vs.filter((v) => v.impact === "serious" || v.impact === "critical");

// The screens, and how to reach each. `mock` screens need a known customer.
const SCREENS: { name: string; mock: boolean; open: (page: Page) => Promise<void> }[] = [
  {
    name: "Log In",
    mock: false,
    open: async (p) => {
      await p.goto("/login");
    },
  },
  {
    name: "signed out",
    mock: false,
    open: async (p) => {
      await p.goto("/login/signed-out");
    },
  },
  {
    name: "locked",
    mock: false,
    open: async (p) => {
      await p.goto("/login/locked");
    },
  },
  {
    name: "invitation expired",
    mock: false,
    open: async (p) => {
      await p.goto("/activate/expired");
    },
  },
  {
    name: "email not found",
    mock: true,
    open: async (p) => {
      await p.goto("/login");
      await enterEmail(p, customer.unknown.email);
      await expect(p.getByRole("heading", { name: "We couldn't find your account" })).toBeVisible();
    },
  },
  {
    name: "password",
    mock: true,
    open: async (p) => {
      await p.goto("/login");
      await enterEmail(p, customer.linked.email);
      await expect(p).toHaveURL(/\/login\/password$/);
    },
  },
  {
    name: "code",
    mock: true,
    open: async (p) => {
      await p.goto("/login");
      await enterEmail(p, customer.linked.email);
      await enterPassword(p, signin.password);
      await expect(p).toHaveURL(/\/login\/verify$/);
    },
  },
  {
    name: "invitation existing account",
    mock: true,
    open: async (p) => {
      await p.goto(`/activate?token=${invites.existingAccount}`);
      await expect(p).toHaveURL(/\/activate\/existing$/, { timeout: 30_000 });
    },
  },
];

test.describe("sign-in accessibility: axe scan", () => {
  for (const screen of SCREENS) {
    // [TC-E502-054] Colour contrast is checked separately below (MPL-1019).
    test(`[MPL347-TC-54] ${screen.name === "invitation expired" ? "[MPL348-TC-25] " : ""}no serious or critical WCAG violations other than contrast: ${screen.name}`, async ({
      page,
    }) => {
      test.skip(screen.mock && !features.mockSignin, SKIP_NO_MOCK_SIGNIN);
      await screen.open(page);
      const found = serious(await axeViolations(page)).filter((v) => v.id !== "color-contrast");
      expect(found, JSON.stringify(found)).toEqual([]);
    });
  }

  // [TC-E502-054, 058] Fails today: footer links 4.02:1 (MPL-1019).
  test("[MPL347-TC-54, 58] text has enough contrast on the Log In screen", async ({ page }) => {
    knownDefect("MPL-1019", "MPL-1019 (MPL347-D5): footer links #007bc7 on #e8f4fa = 4.02:1");
    await page.goto("/login");
    const contrast = (await axeViolations(page)).filter((v) => v.id === "color-contrast");
    expect(contrast, JSON.stringify(contrast)).toEqual([]);
  });
});

test.describe("sign-in accessibility: reflow and text spacing", () => {
  // [TC-E502-059] No sideways scrolling at 320 px, at 200% (640 px of 1280)
  // and with WCAG 1.4.12 text spacing.
  for (const screen of SCREENS) {
    test(`[MPL347-TC-59] ${screen.name === "invitation expired" ? "[MPL348-TC-25] " : ""}no sideways scrolling at 320 px, 200% zoom and wider text spacing: ${screen.name}`, async ({
      page,
    }) => {
      test.skip(screen.mock && !features.mockSignin, SKIP_NO_MOCK_SIGNIN);
      await screen.open(page);
      const sideways = () =>
        page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
        );
      for (const width of [320, 640]) {
        await page.setViewportSize({ width, height: 800 });
        expect(await sideways(), `${width} px`).toBe(false);
      }
      await page.addStyleTag({
        content:
          "*{line-height:1.5!important;letter-spacing:.12em!important;word-spacing:.16em!important}p{margin-bottom:2em!important}",
      });
      expect(await sideways(), "text spacing").toBe(false);
    });
  }
});

test.describe("sign-in accessibility: keyboard and autofill (mock)", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  // [TC-E502-060]
  test("[MPL347-TC-60] fields declare their purpose for autofill", async ({ page }) => {
    await page.goto("/login");
    await expect(page.getByLabel("Email address")).toHaveAttribute("autocomplete", "username");
    await enterEmail(page, customer.linked.email);
    await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute(
      "autocomplete",
      "current-password",
    );
    await enterPassword(page, signin.password);
    await expect(page.getByLabel("Digit 1 of 6")).toHaveAttribute("autocomplete", "one-time-code");
    await expect(page.getByLabel("Digit 1 of 6")).toHaveAttribute("inputmode", "numeric");
  });

  // [TC-E502-055] Type and Enter only, start to finish.
  test("[MPL347-TC-55] a customer signs in with the keyboard alone", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel("Email address").focus();
    await page.keyboard.type(customer.linked.email);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/login\/password$/);
    await page.getByLabel("Password", { exact: true }).focus();
    await page.keyboard.type(signin.password);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/login\/verify$/);
    await page.getByLabel("Digit 1 of 6").focus();
    await page.keyboard.type(signin.code); // the digits move focus on by themselves
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/home$/, { timeout: 20_000 });
  });
});
