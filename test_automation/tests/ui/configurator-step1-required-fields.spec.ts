import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { urls } from "../../support/test-data";

// MPL-1082 (BE : MKX-02 : 02) Step 1 settings: required opportunity fields and the release check.
// Test cases of MPL-1082_Test_Cases.xlsx that can be checked WITHOUT a draft: TC-1082-001/008 (the current list and the
// release check are in the published version), and the "a published version is not changed" part of TC-1082-004/006/009.
//
// READ-ONLY. The required list is the fact mandatory_fields_present (a list of value_present checks); the release check is
// the facts release_requested, released and sales_review_needed. Changing the list needs a DRAFT, an approval and a publish:
// not done (a draft cannot be discarded, and dev already has an open draft that is not ours). The one write-shaped call below
// sends the fact's OWN current expression back to the PUBLISHED version: refused with 409 not_a_draft, and unchanged even if
// it were accepted.
//
//   E2E_ENV=dev npx playwright test configurator-step1-required-fields --workers=1 --retries=0

const JIRA = { type: "jira", description: "MPL-1082" };
const origin = () => new URL(urls.staffWeb).origin;
const REQUIRED = ["legal_name", "address", "primary_contact_email", "specialty", "location_count"];

type Fact = { id: string; fact_key: string; expression: unknown };
type Version = { version_id: string; status: string; editable: boolean; version_no: number; facts: Fact[] };
type Workflow = { versions: Array<{ version_id: string; status: string; is_current: boolean; version_no: number }> };

test.describe("MPL-1082: Step 1 required fields and the release check (read-only)", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 120_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);

  let published: Version | null = null;

  async function load(page: import("@playwright/test").Page): Promise<{ v: Version; drafts: number }> {
    const h = { Origin: origin() };
    const wfs = (await (await page.request.get(`${urls.staffWeb}/wfr/configurator/workflows`, { headers: h })).json()) as Workflow[];
    const list = wfs[0]!.versions;
    const cur = list.find((x) => x.is_current)!;
    const r = await page.request.get(`${urls.staffWeb}/wfr/configurator/versions/${cur.version_id}`, { headers: h });
    expect(r.status()).toBe(200);
    return { v: (await r.json()) as Version, drafts: list.filter((x) => x.status === "draft").length };
  }

  test("[MPL1082-TC-001] the published version lists the five required opportunity fields", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await page.goto(`${urls.staffWeb}/internal/admin/console`);
    const { v, drafts } = await load(page);
    published = v;
    const fact = v.facts.find((f) => f.fact_key === "mandatory_fields_present");
    expect(fact, "the fact mandatory_fields_present exists").toBeTruthy();
    const text = JSON.stringify(fact!.expression);
    for (const f of REQUIRED) expect(text, `required list has ${f}`).toContain(`"value_present":"${f}"`);
    test.info().annotations.push({
      type: "finding",
      description: `published version ${v.version_no} (${v.status}, editable=${v.editable}); open drafts of this workflow: ${drafts}; required list: ${REQUIRED.join(", ")}`,
    });
  });

  test("[MPL1082-TC-006/008] the release check is in the published version: release_requested, released, sales_review_needed", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await page.goto(`${urls.staffWeb}/internal/admin/console`);
    const v = published ?? (await load(page)).v;
    const by = (k: string) => v.facts.find((f) => f.fact_key === k);
    for (const k of ["release_requested", "released", "sales_review_needed"]) expect(by(k), `fact ${k}`).toBeTruthy();
    expect(JSON.stringify(by("released")!.expression)).toContain("release_requested");
    expect(JSON.stringify(by("sales_review_needed")!.expression)).toContain("release_requested");
    // nothing reaches the customer before Sales: the step-1 milestone "shell account requested" waits for released
    const m = by("milestone_shell_account_requested");
    test.info().annotations.push({ type: "finding", description: `milestone_shell_account_requested expression: ${JSON.stringify(m?.expression ?? null)}` });
  });

  test("[MPL1082-TC-004/009] a change to a PUBLISHED version is refused (409 not_a_draft); nothing is stored", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await page.goto(`${urls.staffWeb}/internal/admin/console`);
    const v = published ?? (await load(page)).v;
    expect(v.editable, "the published version is not editable").toBe(false);
    const fact = v.facts.find((f) => f.fact_key === "mandatory_fields_present")!;
    // the fact's own current expression: a no-op even if the call were accepted
    const r = await page.request.patch(`${urls.staffWeb}/wfr/configurator/facts/${fact.id}`, {
      headers: { Origin: origin() },
      data: { expression: fact.expression },
    });
    let code = "";
    try {
      code = String(((await r.json()) as { error?: { code?: string } }).error?.code ?? "");
    } catch {
      /* not JSON */
    }
    test.info().annotations.push({ type: "answer", description: `${r.status()} ${code}` });
    expect(r.status()).toBe(409);
    expect(code).toBe("not_a_draft");
    // read again: unchanged
    const again = (await load(page)).v.facts.find((f) => f.fact_key === "mandatory_fields_present")!;
    expect(JSON.stringify(again.expression)).toBe(JSON.stringify(fact.expression));
  });
});
