import { describe, expect, it } from "vitest";
import { CaseViewDetailSchema, CaseViewDraftInputSchema, CaseViewSchema } from "../caseView";

describe("case view schemas", () => {
  it("reads a department view with its fields", () => {
    const parsed = CaseViewSchema.parse({
      mode: "department",
      case_id: "c1",
      template_code: "credit",
      header: { customer_name: "Patel Ophthalmology", own_progress: { done: 1, total: 2 } },
      fields: [{ key: "services", label: "Services", data_type: "json", value: ["a"] }],
    });
    expect(parsed.fields[0]?.key).toBe("services");
  });

  it("reads a full view with no fields", () => {
    expect(CaseViewSchema.parse({ mode: "full", case_id: "c1", header: {}, fields: [] }).mode).toBe(
      "full",
    );
  });

  it("refuses an unknown mode", () => {
    expect(() =>
      CaseViewSchema.parse({ mode: "other", case_id: "c", header: {}, fields: [] }),
    ).toThrow();
  });

  it("reads a template with no draft", () => {
    const detail = CaseViewDetailSchema.parse({
      code: "credit",
      published: null,
      draft: null,
      roles: [],
      header_options: [],
      addable_fields: [],
    });
    expect(detail.draft).toBeNull();
  });

  it("needs a name for a draft", () => {
    expect(
      CaseViewDraftInputSchema.safeParse({ name: "", header_fields: [], fields: [] }).success,
    ).toBe(false);
  });
});
