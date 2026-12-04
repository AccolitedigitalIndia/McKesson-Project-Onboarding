import { afterEach, describe, expect, it, vi } from "vitest";
import { hasRole, loadAccess } from "../access";
import { queryClient } from "../queryClient";

afterEach(() => {
  queryClient.clear();
  vi.unstubAllGlobals();
});

function respond(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );
}

describe("loadAccess", () => {
  it("reads the access status", async () => {
    respond(200, { status: "granted", roles: ["admin"], name: "A", email: "a@x" });
    const access = await loadAccess();
    expect(access.status).toBe("granted");
    expect(hasRole(access, "admin")).toBe(true);
    expect(hasRole(access, "specialist")).toBe(false);
  });

  it("treats an unknown status as no access (fail closed)", async () => {
    respond(200, { status: "superuser", roles: ["admin"] });
    const access = await loadAccess();
    expect(access.status).toBe("no_app_access");
    expect(hasRole(access, "admin")).toBe(false);
  });

  it("surfaces HTTP errors with their status", async () => {
    respond(401, { detail: "Not authenticated" });
    await expect(loadAccess()).rejects.toMatchObject({ status: 401 });
  });
});
