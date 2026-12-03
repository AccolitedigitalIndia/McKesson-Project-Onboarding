import { expect, test } from "../../support/fixtures";

// Legal pages (/legal/<slug>), public and linked from the footer of the
// sign-in screens. The text comes from the BFF, which reads it from an
// external source (mckesson.com or a supplied copy), so these tests do not
// depend on the document body: only on the page, its title and its links.

const SLUGS = [
  { slug: "terms-of-use", title: /terms/i },
  { slug: "privacy-notice", title: /privacy/i },
  { slug: "do-not-sell", title: /not sell/i },
] as const;

test.describe("legal pages", () => {
  for (const { slug, title } of SLUGS) {
    test(`/legal/${slug} opens without signing in`, async ({ page }) => {
      await page.goto(`/legal/${slug}`);
      await expect(page).toHaveURL(new RegExp(`/legal/${slug}$`));
      // The h1 shows while loading, on failure and once loaded.
      await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
    });
  }

  test("unknown document shows page not found", async ({ page }) => {
    await page.goto("/legal/not-a-document");
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
    await expect(page.getByText("We couldn't find that page.")).toBeVisible();
  });

  test("back link returns to sign in", async ({ page }) => {
    await page.goto("/legal/terms-of-use");
    await page.getByRole("link", { name: "Back to sign in" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });
});

test.describe("legal links on the login screen", () => {
  test("terms of use link in the agreement line opens the terms page", async ({ page }) => {
    await page.goto("/login");
    await page.getByRole("link", { name: "Terms of Use" }).first().click();
    await expect(page).toHaveURL(/\/legal\/terms-of-use$/);
  });

  // The Privacy Notice still points at McKesson's site by default
  // (VITE_LEGAL_EXTERNAL_DOCUMENTS), so it is either the portal page or an
  // https link to McKesson's published notice.
  test("privacy notice link points at the portal page or McKesson's notice", async ({ page }) => {
    await page.goto("/login");
    const link = page.getByRole("link", { name: "Privacy Notice" }).first();
    await expect(link).toHaveAttribute(
      "href",
      /^(\/legal\/privacy-notice|https:\/\/.*mckesson\.com\/.*privacy)/,
    );
  });

  test("footer shows the copyright and the legal links", async ({ page }) => {
    await page.goto("/login");
    await expect(page.getByText("©2026 McKesson Corporation")).toBeVisible();
    for (const name of [
      "Do Not Sell My Information",
      "Privacy Notice",
      "Terms of Use",
      "Contact Us",
    ]) {
      await expect(page.getByRole("link", { name }).first()).toBeVisible();
    }
  });
});
