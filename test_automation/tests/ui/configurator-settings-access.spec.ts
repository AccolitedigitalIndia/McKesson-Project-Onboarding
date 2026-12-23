import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { urls } from "../../support/test-data";

// MPL-1081 (BE : MKX-02 : 01) Step 1 settings API. Test cases of MPL-1081_Test_Cases.xlsx: TC-1081-001/002 (read, unknown
// key) and TC-1081-013 (a non-admin is refused).
//
// FINDING: no Step 1 settings route was found in the repo (only /step2-settings and the generic configurator routes), so
// these tests use the generic READ routes the staff web offers, /wfr/configurator/**. They do NOT test Step 1 settings.
// READ-ONLY: no setting is written. The one write call (sales, TC-013) is aimed at a random id that matches nothing, so
// nothing can be stored even if it were wrongly allowed.
//
//   E2E_ENV=dev npx playwright test configurator-settings-access --workers=1 --retries=0

const JIRA = { type: "jira", description: "MPL-1081" };
const origin = () => new URL(urls.staffWeb).origin;
const NO_SUCH = "00000000-0000-4000-8000-000000000081";

test.describe("MPL-1081: configurator settings routes, read-only", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 120_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);

  test("[MPL1081-TC-001] admin reads the current settings (generic read, Step 2 settings and the workflow list)", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await page.goto(`${urls.staffWeb}/internal/admin/console`);
    const h = { Origin: origin() };
    const s2 = await page.request.get(`${urls.staffWeb}/wfr/configurator/step2-settings`, { headers: h });
    const wf = await page.request.get(`${urls.staffWeb}/wfr/configurator/workflows`, { headers: h });
    const step1 = await page.request.get(`${urls.staffWeb}/wfr/configurator/step1-settings`, { headers: h });
    test.info().annotations.push({
      type: "finding",
      description: `step2-settings ${s2.status()}, workflows ${wf.status()}, step1-settings ${step1.status()} (a Step 1 route is expected by the story)`,
    });
    expect(s2.status()).toBe(200);
    expect(wf.status()).toBe(200);
    const body = (await s2.json()) as Record<string, unknown>;
    expect(Object.keys(body)).toEqual(expect.arrayContaining(["workflow_key", "current", "link_lifetime_hours"]));
  });

  test("[MPL1081-TC-002] reading a setting that does not exist answers not found", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await page.goto(`${urls.staffWeb}/internal/admin/console`);
    const r = await page.request.get(`${urls.staffWeb}/wfr/configurator/versions/${NO_SUCH}`, { headers: { Origin: origin() } });
    test.info().annotations.push({ type: "answer", description: `${r.status()}` });
    expect(r.status()).toBe(404);
    let code = "";
    try {
      const b = (await r.json()) as { error?: { code?: string; message?: string } };
      code = String(b.error?.code ?? "");
    } catch {
      /* not JSON */
    }
    test.info().annotations.push({ type: "error code", description: code });
  });

  test("[MPL1081-TC-013] a salesperson (no configurator access) is refused a read and a write", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "sales" });
    await page.goto(`${urls.staffWeb}/`);
    const h = { Origin: origin() };
    const read = await page.request.get(`${urls.staffWeb}/wfr/configurator/step2-settings`, { headers: h });
    const readList = await page.request.get(`${urls.staffWeb}/wfr/configurator/workflows`, { headers: h });
    // a write aimed at an id that matches nothing: refused for permission, or 404 if it were allowed; never stored
    const write = await page.request.patch(`${urls.staffWeb}/wfr/configurator/steps/${NO_SUCH}`, { headers: h, data: {} });
    test.info().annotations.push({ type: "answers", description: `read ${read.status()}, list ${readList.status()}, write ${write.status()}` });
    expect(read.status()).toBe(403);
    expect(readList.status()).toBe(403);
    expect(write.status()).toBe(403);
  });
});
