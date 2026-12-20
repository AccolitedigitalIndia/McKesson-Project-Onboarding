import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CASE_VIEWS } from "../../../content/caseViewCopy";
import { CaseViewAdminPage } from "../CaseViewAdminPage";

const field = (key: string, label: string) => ({ key, label, data_type: "text" });
const template = (status: "draft" | "published", version: number, keys: string[]) => ({
  code: "credit",
  version_no: version,
  status,
  name: "Credit case view",
  department: "credit",
  header_fields: ["customer_name", "status"],
  fields: keys.map((k) => field(k, k === "services" ? "Services" : "Locations")),
});
const detail = (draft: ReturnType<typeof template> | null) => ({
  code: "credit",
  published: template("published", 1, ["location_count"]),
  draft,
  roles: ["credit.specialist", "credit.team_lead"],
  header_options: ["customer_name", "case_id", "status"],
  addable_fields: [field("location_count", "Locations"), field("services", "Services")],
});

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function mount(handler: (url: string, init?: RequestInit) => Response) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <CaseViewAdminPage />
    </QueryClientProvider>,
  );
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("CaseViewAdminPage", () => {
  it("saves a draft with the chosen fields and keeps publish for a saved draft", async () => {
    let draft: ReturnType<typeof template> | null = null;
    const fetchMock = mount((url, init) => {
      if (url === "/workflow/case-views") {
        return json(200, [
          {
            code: "credit",
            name: "Credit",
            department: "credit",
            published_version: 1,
            has_draft: draft !== null,
          },
        ]);
      }
      if (url === "/workflow/case-views/credit/draft" && init?.method === "PUT") {
        draft = template("draft", 2, ["location_count", "services"]);
        return json(200, draft);
      }
      if (url === "/workflow/case-views/credit") return json(200, detail(draft));
      return json(404, {});
    });
    await screen.findByText("Locations");
    const publish = screen.getByRole("button", { name: CASE_VIEWS.publish });
    expect((publish as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(screen.getByLabelText(CASE_VIEWS.addLabel), { target: { value: "services" } });
    fireEvent.click(screen.getByRole("button", { name: CASE_VIEWS.add }));
    fireEvent.click(screen.getByRole("button", { name: CASE_VIEWS.save }));

    await screen.findByText(CASE_VIEWS.saved);
    const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({
      name: "Credit case view",
      header_fields: ["customer_name", "status"],
      fields: ["location_count", "services"],
    });
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: CASE_VIEWS.publish }) as HTMLButtonElement).disabled,
      ).toBe(false),
    );
  });

  it("explains a refused field in a sentence, not a code", async () => {
    mount((url, init) => {
      if (url === "/workflow/case-views") {
        return json(200, [
          {
            code: "credit",
            name: "Credit",
            department: "credit",
            published_version: 1,
            has_draft: false,
          },
        ]);
      }
      if (init?.method === "PUT") {
        return json(422, { error: { code: "field_not_allowed", message: "x", reference: "r" } });
      }
      return json(200, detail(null));
    });
    await screen.findByText("Locations");
    fireEvent.click(screen.getByRole("button", { name: CASE_VIEWS.save }));
    expect(await screen.findByText(CASE_VIEWS.errors.field_not_allowed!)).toBeTruthy();
  });
});
