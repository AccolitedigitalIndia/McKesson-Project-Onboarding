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
    fireEvent.change(screen.getByLabelText(T.reasonAddLabel), {
      target: { value: " new screen " },
    });
    fireEvent.click(screen.getByRole("button", { name: T.add }));
    expect(await screen.findByText(T.added)).toBeTruthy();
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      code: "x.y",
      description: null,
      reason: "new screen",
    });
    status = 409;
    fireEvent.change(screen.getByLabelText(T.codeLabel), { target: { value: "x.y" } });
    fireEvent.change(screen.getByLabelText(T.reasonAddLabel), { target: { value: "again" } });
    fireEvent.click(screen.getByRole("button", { name: T.add }));
    expect(await screen.findByText(T.errors.code_conflict!)).toBeTruthy();
  });

  it("saves exactly the ticked permissions for the chosen role", async () => {
    let saved = false;
    const fetchMock = mount((url, init) => {
      if (url === "/api/admin/access/auth-groups/r1/permissions" && init?.method === "PUT") {
        saved = true;
        return json(200, { items: [] });
      }
      if (url === "/api/admin/access/auth-groups/r1/permissions")
        return json(200, {
          items: [
            { uid: "m1", group_uid: "r1", permission_uid: "p1" },
            ...(saved ? [{ uid: "m2", group_uid: "r1", permission_uid: "p2" }] : []),
          ],
        });
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    await screen.findByText("task.reassign");
    fireEvent.change(screen.getByLabelText(T.roleLabel), { target: { value: "r1" } });
    const first = await screen.findByRole("checkbox", { name: /queue\.view_own/ });
    await waitFor(() => expect((first as HTMLInputElement).checked).toBe(true));
    fireEvent.click(screen.getByRole("checkbox", { name: /task\.reassign/ }));
    fireEvent.change(screen.getByLabelText(T.reasonRoleLabel), {
      target: { value: "leads reassign tasks" },
    });
    fireEvent.click(screen.getByRole("button", { name: T.save }));
    expect(await screen.findByText(T.saved)).toBeTruthy();
    const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
    const sent = JSON.parse(String(put?.[1]?.body));
    expect(sent.permission_uids.sort()).toEqual(["p1", "p2"]);
    expect(sent.reason).toBe("leads reassign tasks");
  });

  it("will not add, switch or save anything until a reason is given", async () => {
    const fetchMock = mount((url) => {
      if (url === "/api/admin/access/auth-groups/r1/permissions")
        return json(200, { items: [{ uid: "m1", group_uid: "r1", permission_uid: "p1" }] });
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    await screen.findByText("task.reassign");
    const disabled = (name: string) =>
      (screen.getByRole("button", { name }) as HTMLButtonElement).disabled;

    fireEvent.change(screen.getByLabelText(T.codeLabel), { target: { value: "x.y" } });
    expect(disabled(T.add)).toBe(true);
    fireEvent.change(screen.getByLabelText(T.reasonAddLabel), { target: { value: "   " } });
    expect(disabled(T.add)).toBe(true); // blanks are no reason
    fireEvent.change(screen.getByLabelText(T.reasonAddLabel), { target: { value: "why" } });
    expect(disabled(T.add)).toBe(false);

    expect(disabled(`task.reassign: ${T.switchOff}`)).toBe(true);
    fireEvent.change(screen.getByLabelText(T.reasonSwitchLabel), { target: { value: "why" } });
    expect(disabled(`task.reassign: ${T.switchOff}`)).toBe(false);

    fireEvent.change(screen.getByLabelText(T.roleLabel), { target: { value: "r1" } });
    await screen.findByRole("checkbox", { name: /queue\.view_own/ });
    fireEvent.click(screen.getByRole("checkbox", { name: /task\.reassign/ }));
    expect(disabled(T.save)).toBe(true);
    fireEvent.change(screen.getByLabelText(T.reasonRoleLabel), { target: { value: "why" } });
    expect(disabled(T.save)).toBe(false);
    expect(fetchMock.mock.calls.some(([, init]) => init?.method)).toBe(false); // nothing was sent
  });

  it("switches a permission off with a PATCH and names the permission on the button", async () => {
    const fetchMock = mount((url, init) => {
      if (init?.method === "PATCH") return json(200, perm("p1", "queue.view_own", false));
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    const button = await screen.findByRole("button", { name: `queue.view_own: ${T.switchOff}` });
    fireEvent.change(screen.getByLabelText(T.reasonSwitchLabel), {
      target: { value: "no longer used" },
    });
    fireEvent.click(button);
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(true),
    );
    const patch = fetchMock.mock.calls.find(([, i]) => i?.method === "PATCH");
    expect(String(patch?.[0])).toBe("/api/admin/access/auth-permissions/p1");
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({
      is_active: false,
      reason: "no longer used",
    });
  });

  it("keeps an inactive permission the role carries listed after it is unticked, and keeps the ticks when a save fails", async () => {
    mount((url, init) => {
      if (url === "/api/admin/access/auth-groups/r1/permissions" && init?.method === "PUT")
        return json(403, { code: "forbidden" });
      if (url === "/api/admin/access/auth-groups/r1/permissions")
        return json(200, { items: [{ uid: "m3", group_uid: "r1", permission_uid: "p3" }] });
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: permissions, total: 3 });
      return json(200, { items: [role], total: 1 });
    });
    await screen.findByText("task.reassign");
    fireEvent.change(screen.getByLabelText(T.roleLabel), { target: { value: "r1" } });
    const old = await screen.findByRole("checkbox", { name: /old\.one/ });
    await waitFor(() => expect((old as HTMLInputElement).checked).toBe(true));
    fireEvent.click(old);
    expect(screen.getByRole("checkbox", { name: /old\.one/ })).toBeTruthy();
    fireEvent.change(screen.getByLabelText(T.reasonRoleLabel), { target: { value: "why" } });
    fireEvent.click(screen.getByRole("button", { name: T.save }));
    expect(await screen.findByText(T.forbidden)).toBeTruthy();
    expect((screen.getByRole("checkbox", { name: /old\.one/ }) as HTMLInputElement).checked).toBe(
      false,
    );
    expect(screen.getByText(new RegExp(T.unsaved.replace(".", "\\.")))).toBeTruthy();
  });

  it("does not let roles.manage be taken from the administrator role or switched off", async () => {
    const admin = { ...role, uid: "r9", group_name: "portal.admin" };
    mount((url) => {
      if (url === "/api/admin/access/auth-groups/r9/permissions")
        return json(200, { items: [{ uid: "m1", group_uid: "r9", permission_uid: "p7" }] });
      if (url.startsWith("/api/admin/access/auth-permissions"))
        return json(200, { items: [perm("p7", "roles.manage")], total: 1 });
      return json(200, { items: [admin], total: 1 });
    });
    const off = await screen.findByRole("button", { name: `roles.manage: ${T.switchOff}` });
    expect((off as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(T.roleLabel), { target: { value: "r9" } });
    const box = await screen.findByRole("checkbox", { name: /roles\.manage/ });
    expect((box as HTMLInputElement).disabled).toBe(true);
  });
});
