import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PERMISSIONS_ADMIN as T } from "../../../content/permissionsCopy";
import { PermissionsAdminPage } from "../PermissionsAdminPage";

const perm = (uid: string, code: string, is_active = true) => ({
  uid,
  code,
  description: `${code} description`,
  is_active,
});
const role = {
  uid: "r1",
  group_name: "credit.team_lead",
  role_type: "internal",
  description: null,
  is_active: true,
};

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
      <PermissionsAdminPage />
    </QueryClientProvider>,
  );
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

const permissions = [
  perm("p1", "queue.view_own"),
  perm("p2", "task.reassign"),
  perm("p3", "old.one", false),
];

describe("PermissionsAdminPage", () => {
  it("lists every permission and filters them by the search text", async () => {
    mount((url) => {
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    expect(await screen.findByText("queue.view_own")).toBeTruthy();
    expect(screen.getByText("old.one")).toBeTruthy();
    fireEvent.change(screen.getByLabelText(T.searchLabel), { target: { value: "reassign" } });
    expect(screen.queryByText("queue.view_own")).toBeNull();
    expect(screen.getByText("task.reassign")).toBeTruthy();
  });

  it("adds a permission and shows the service's refusal of a code that exists", async () => {
    let status = 201;
    const fetchMock = mount((url, init) => {
      if (url === "/api/admin/access/auth-permissions" && init?.method === "POST")
        return status === 201 ? json(201, perm("p9", "x.y")) : json(409, { code: "code_conflict" });
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    await screen.findByText("queue.view_own");
    fireEvent.change(screen.getByLabelText(T.codeLabel), { target: { value: "x.y" } });
    fireEvent.click(screen.getByRole("button", { name: T.add }));
    expect(await screen.findByText(T.added)).toBeTruthy();
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ code: "x.y", description: null });
    status = 409;
    fireEvent.change(screen.getByLabelText(T.codeLabel), { target: { value: "x.y" } });
    fireEvent.click(screen.getByRole("button", { name: T.add }));
    expect(await screen.findByText(T.errors.code_conflict!)).toBeTruthy();
  });

  it("saves exactly the ticked permissions for the chosen role", async () => {
    const fetchMock = mount((url, init) => {
      if (url === "/api/admin/access/auth-groups/r1/permissions" && init?.method === "PUT")
        return json(200, { items: [] });
      if (url === "/api/admin/access/auth-groups/r1/permissions")
        return json(200, { items: [{ uid: "m1", group_uid: "r1", permission_uid: "p1" }] });
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    await screen.findByText("task.reassign");
    fireEvent.change(screen.getByLabelText(T.roleLabel), { target: { value: "r1" } });
    const first = await screen.findByRole("checkbox", { name: /queue\.view_own/ });
    await waitFor(() => expect((first as HTMLInputElement).checked).toBe(true));
    fireEvent.click(screen.getByRole("checkbox", { name: /task\.reassign/ }));
    fireEvent.click(screen.getByRole("button", { name: T.save }));
    expect(await screen.findByText(T.saved)).toBeTruthy();
    const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body)).permission_uids.sort()).toEqual(["p1", "p2"]);
  });
});
